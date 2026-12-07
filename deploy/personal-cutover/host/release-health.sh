#!/usr/bin/env bash
# 운영 후보의 이미지와 JAR, health, 최근 애플리케이션 오류 건수만 조회한다.
set -Eeuo pipefail
token=$(curl --noproxy '*' -fsS --max-time 3 -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' http://169.254.169.254/latest/api/token)
test "$(curl --noproxy '*' -fsS --max-time 3 -H "X-aws-ec2-metadata-token: $token" http://169.254.169.254/latest/meta-data/instance-id)" = EXPECTED_MACHINE
python3 - <<'HEALTH_PY'
import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess

state=Path('/var/lib/rougether-personal-cutover/serving')
ref=' '.join(os.environ['SSM_'+k] for k in ('Snapshot','Digest','ConfigDigest','Bundle'))
if not (state/'accepted-writes').exists():
    if ((state/'selection').read_text().strip()!=ref or (state/'warmed').exists() or
        (state/'sealing').exists() or (state/'sealed').exists()):
        raise RuntimeError('Unexpected pre-activation state')
    summary={}
    for svc in ('user-api','admin-api'):
        matches=subprocess.check_output(['docker','ps','-aq','--no-trunc','--filter','label=com.docker.compose.project=rougether-release','--filter','label=com.docker.compose.service='+svc],text=True).splitlines()
        cid,=matches
        assert re.fullmatch('[0-9a-f]{64}',cid)
        fact=subprocess.check_output(['docker','inspect','-f','{{.State.Status}} {{.State.ExitCode}} {{.State.OOMKilled}}',cid],text=True).strip()
        logs=subprocess.check_output(['docker','logs','--tail','1600',cid],stderr=subprocess.STDOUT).decode(errors='replace')
        classes=sorted(set(re.findall(r'Caused by: ([A-Za-z0-9_.$]+(?:Exception|Error))',logs)))
        labels={
            'database-read-only':'read only','read-only':'read-only','permission':'permission denied',
            'access':'access denied','dns':'unknown host','refused':'connection refused','timeout':'timed out',
            'tls':'pkix','trust-store':'truststore','jdbc':'communications link failure',
            'missing-table':"doesn’t exist",'unresolved-property':'could not resolve placeholder',
            'no-bean':'no qualifying bean','missing-path':'no such file','templating':'could not resolve',
            'jdbc-driver':'no suitable driver','expired-cert':'certificateexpired','memory':'outofmemory',
            'binary-config':'malformedinput','file-permissions':'accessdeniedexception'}
        properties=sorted(set(re.findall(r"Could not resolve placeholder '([A-Za-z0-9_.-]+)'",logs)))
        beans=sorted(set(re.findall(r"Error creating bean with name '([A-Za-z0-9_.-]+)'",logs)))
        sql=sorted(set(re.findall(r"SQLState: ([0-9A-Z]{5})",logs)))
        denied=[line.lower() for line in logs.splitlines() if 'permission denied' in line.lower()]
        fixed=['/app/app.jar','sha256sum','/tmp','/run/rougether/config','/run/rougether-identity','/bin/sh','/opt/java','/app','/dev/null','/usr/bin','java','trust.p12']
        jar=Path('/home/ubuntu/rougether-stage')/(svc+'.jar')
        st=jar.stat()
        summary[svc]=dict(state=fact,causes=classes,deniedPaths=[x for x in fixed if any(x in line for line in denied)],jarOwner=st.st_uid,jarMode=oct(st.st_mode & 0o777),observations=[k for k,v in labels.items() if v in logs.lower()],
                          missingProperties=properties,beans=beans,sqlStates=sql)
    print(json.dumps(dict(startup=True,snapshot=os.environ['SSM_Snapshot'],services=summary)))
    raise SystemExit(0)
if ((state/'accepted-writes').read_text().strip()!=ref or (state/'selection').read_text().strip()!=ref or
    (state/'sealing').exists() or (state/'sealed').exists()):
    raise RuntimeError('Selected writer is not active')
services={'user-api':(8080,'/api/v1/health','8ae9387d6b4c8bb0741a058170c43c15518db6c00116c03fc77d4dfb91f094a2'),
          'admin-api':(8081,'/admin/health','2d0f2b7b33cd00ad7201ae2a7504f9c94c363374e915a27f900bbeeb0a92677b'),
          'batch':(8082,'/actuator/health','d0cddb42c2d814425c3830358f1014e5548d89054fc25fcfc139307856313024')}
image='eclipse-temurin@sha256:f9e65324a37f28209ce7dd0e5149a7aa954520ed936fb87813cf6ded2400a112'
def read(*args):return subprocess.check_output(args,text=True,stderr=subprocess.DEVNULL).strip()
checked={}
for name,(port,path,digest) in services.items():
    live=state/'blue-green-live'
    if live.exists() and name in ('user-api','admin-api'):
        release=live.read_text().strip()
        if not re.fullmatch('[a-f0-9]{40}',release):raise RuntimeError('Invalid active release')
        container,=read('docker','ps','--no-trunc','-q','--filter','label=rougether.rollout='+release,'--filter','name=^/rt-final-'+name+'$').splitlines()
    else:
        container,=read('docker','ps','--no-trunc','-q','--filter','label=com.docker.compose.project=rougether-release','--filter','label=com.docker.compose.service='+name).splitlines()
    if not re.fullmatch('[a-f0-9]{64}',container):raise RuntimeError('Unexpected application identity')
    # Never print or persist the container environment or a raw log line.
    facts=json.loads(read('docker','inspect',container))[0]
    actual=read('docker','exec',container,'sha256sum','/app/app.jar').split()[0]
    if actual!=digest or facts['Config']['Image']!=image:raise RuntimeError('Application image or JAR differs')
    pid=str(facts['State']['Pid'])
    if not pid.isdigit() or int(pid)<=0:raise RuntimeError('Application stopped')
    status=int(read('nsenter','-t',pid,'-n','--','curl','--noproxy','*','--silent','--max-time','5','-o','/dev/null','-w','%{http_code}',f'http://127.0.0.1:{port}{path}'))
    start=dt.datetime.fromisoformat(re.sub(r'(\.\d{6})\d+',r'\1',facts['State']['StartedAt']).replace('Z','+00:00'))
    age=max(0,int((dt.datetime.now(dt.timezone.utc)-start).total_seconds()))
    errors=0
    with subprocess.Popen(['docker','logs','--since','1h',container],stdout=subprocess.PIPE,stderr=subprocess.STDOUT) as logs:
        for line in logs.stdout:
            if re.search(rb'\b(?:ERROR|FATAL)\b',line):errors+=1
        if logs.wait()!=0:raise RuntimeError('Container log reader failed')
    end=json.loads(read('docker','inspect',container))[0]['State']
    if not end['Running'] or end['StartedAt']!=facts['State']['StartedAt']:raise RuntimeError('Application restarted during inspection')
    checked[name]={'health':status,'imageDigest':facts['Image'],'jarDigest':actual,'errorOrFatalLines':errors,
                   'currentContainerSeconds':age,'coversLastHour':age>=3600}
if (state/'sealing').exists() or (state/'sealed').exists():raise RuntimeError('Target was sealed during inspection')
print(json.dumps(dict(snapshot=os.environ['SSM_Snapshot'],services=checked,windowSeconds=3600)))
HEALTH_PY
