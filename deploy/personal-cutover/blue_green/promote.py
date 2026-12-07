"""트래픽 전환과 복귀. 재시작 가능한 기존 슬롯은 복귀를 확인할 때까지 보존한다."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import handoff
from source_settings import validated
from slot import (
    APPS, BASE, CSS, GREEN, HAP, HASHES, JARS, JRE, NET, OLD, ORIGIN, RAM, RELEASE,
    config, digest, docker, flags, haproxy, inspect, local_cert, now, peer, pull,
    require, run, run_app, sessions, transfer_server, ui,
)

DB='rt-transient-db'
TROUTE='rt-transient-edge'
FROUTE='rt-permanent-edge'
COIN_SQL = None
ENDPOINTS={'user-api':'https://43.203.93.12/api/v1/health','admin-api':'https://43.203.93.12:8443/login'}
DEFAULTS='global\n  maxconn 2048\ndefaults\n  mode http\n  timeout connect 3s\n  timeout client 60s\n  timeout server 60s\n  timeout tunnel 1h\n'


def route(temp):
    label=('temporary-' if temp else 'final-')+RELEASE
    cfg=DEFAULTS
    for i,(app,(port,health)) in enumerate(APPS.items()):
        target=(f'{GREEN}:{18443+i} ssl verify required ca-file /etc/peer.pem crt /etc/slot.pem'
                if temp else f'172.29.242.{2+i}:{port}')
        # The admin listener rejects all unauthenticated bridge requests. Its full
        # authenticated health is checked separately before routing either gateway.
        check=('  option tcp-check\n' if app=='admin-api' else
               f'  option httpchk GET {health}\n  http-check expect status 200\n')
        cfg+=f'listen {app}\n  bind :{port}\n{check}  http-response set-header X-Rougether-Slot {label}\n  server active {target} check inter 2s\n'
    return cfg


def internal_response(host,port,path):
    # Never forward this header through a redirect, environment proxy, or command argument.
    headers={}
    if port==8081:
        folder=(config() if (BASE/'serving/selection').is_file() else RAM/'config')
        headers['X-Rougether-Admin-Origin']=(folder/'admin-api/ADMIN_ORIGIN_SECRET').read_text().strip()
    connection=http.client.HTTPConnection(host,port,timeout=4)
    try:
        connection.request('GET',path,headers=headers)
        response=connection.getresponse()
        return response.status,response.read(200000)
    finally:
        connection.close()


def local_status(host,port,path):
    return internal_response(host,port,path)[0]==200


def wait_for(test,seconds,msg):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        try:
            if test():
                return
        except (RuntimeError,OSError):
            pass
        time.sleep(2)
    raise RuntimeError(msg)


def public(slot):
    for url in ENDPOINTS.values():
        req=urllib.request.Request(url+'?slotprobe='+str(time.time_ns()),headers={'Cache-Control':'no-cache'})
        with urllib.request.urlopen(req,timeout=5) as r:
            if r.status!=200 or r.headers.get('X-Rougether-Slot','')!=slot:
                return False
    return True


def stop_owned(name):
    ids=docker('ps','-aq','--filter','name=^/'+name+'$').strip()
    if ids:
        require(inspect(name)['Config']['Labels'].get('rougether.rollout')==RELEASE,'different rollout owns '+name)
        docker('rm','-f',name)


def retire_failed_warmup(name):
    # Exact previous failed run, before public traffic. Only its two temp JVMs and
    # private DB relay can be replaced. Recheck ownership even on a retry.
    require(name in (DB,'rt-temp-user-api','rt-temp-admin-api'),'unexpected warmup component')
    if docker('ps','-aq','--filter','name=^/'+name+'$').strip():
        owner=inspect(name)['Config']['Labels'].get('rougether.rollout')
        if owner=='c8009ae1528a3ad1274d8e7e928747b7d1fc15f7':
            docker('rm','-f',name)
        else:
            stop_owned(name)


def setup():
    result=local_cert(GREEN)
    require(run('findmnt','-no','FSTYPE','-T',RAM).strip()==b'tmpfs' and not Path('/proc/swaps').read_text().splitlines()[1:],'temporary host storage')
    docker('pull',HAP,timeout=160)
    return {'peer':result}


def prepare():
    cf=config()
    for app,old in OLD.items():
        info=inspect(old)
        require(info['State']['Running'] and info['Config']['Image']==JRE and
                info['Config']['Labels'].get('com.docker.compose.service')==app,'unexpected production slot')
        require(digest(JARS/(app+'.jar'))==HASHES[app+'.jar'],'active JAR digest changed')
        require(any(m['Source']==str(JARS/(app+'.jar')) and m['Destination']=='/app/app.jar' and not m['RW'] for m in info['Mounts']),'unexpected active artifact')
    require(public(''),'unexpected public origin')
    # No export or proxy replacement while a previous transition is carrying traffic.
    require(not docker('ps','-q','--filter','name=^/'+TROUTE+'$').strip(),'temporary route already active')
    if subprocess.run(['systemctl','is-active','--quiet','rt-green-artifacts.service']).returncode==0:
        run('systemctl','stop','rt-green-artifacts.service')
    cert=peer()
    own=local_cert(ORIGIN)
    cipher=handoff.export(cf,sessions(),RELEASE,cert,handoff.fingerprint(cert),now())
    (RAM/'settings.cms').write_bytes(cipher)
    (RAM/'flags.json').write_text(json.dumps(flags()))
    cfg=DEFAULTS.replace('mode http','mode tcp')+f'listen db\n  bind {ORIGIN}:13306\n  tcp-request connection reject if !{{ src {GREEN} }}\n  server database 172.29.243.2:3306\n'
    retire_failed_warmup(DB)
    haproxy(DB,RAM,cfg,'host')
    run('systemd-run','--quiet','--collect','--unit=rt-green-artifacts','--property=RuntimeMaxSec=900',
        '--property=LimitCORE=0','--property=StandardOutput=null','--property=StandardError=null',
        '/usr/bin/python3','-B',str(Path(__file__).resolve()),'serve')
    return {'peer':own,'sha':hashlib.sha256(cipher).hexdigest()}


def warm():
    peer()
    for name,sha in HASHES.items():
        p=RAM/name
        if not p.exists() or digest(p)!=sha:
            pull(name,p)
        require(digest(p)==sha,'candidate JAR digest')
    pull('settings.cms',RAM/'settings.cms')
    pull('flags.json',RAM/'flags.json')
    env=json.loads((RAM/'flags.json').read_text())
    require(validated(env)==env and env.get('BILLING_COIN_FALLBACK_ENABLED')=='true','candidate feature flags')
    # A prior attempt can only be replaced before any traffic can arrive.
    if docker('ps','-q','--filter','name=^/rt-temp-tls$').strip():
        # prepare() has verified the original public route and absence of its temp proxy.
        stop_owned('rt-temp-tls')
    for app in APPS:
        retire_failed_warmup('rt-temp-'+app)
    dst=RAM/'config'
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(mode=0o700)
    handoff.import_bundle((RAM/'settings.cms').read_bytes(),os.environ['SSM_Digest'],RAM/'cert.pem',RAM/'key.pem',dst,RELEASE,now())
    ui(RAM,RAM/'admin-api.jar')
    cfg=DEFAULTS
    for i,(app,(port,path)) in enumerate(APPS.items()):
        run_app(app,True,RAM,dst,env)
        cfg+=f'listen {app}\n  bind {GREEN}:{18443+i} ssl crt /etc/slot.pem verify required ca-file /etc/peer.pem\n  tcp-request connection reject if !{{ src {ORIGIN} }}\n  server app 127.0.0.1:{port} check\n'
    try:
        wait_for(lambda:all(local_status('127.0.0.1',p,h) for p,h in APPS.values()),220,'temporary JVM readiness')
    except RuntimeError:
        info=[]
        for app,(port,path) in APPS.items():
            try:
                code=internal_response('127.0.0.1',port,path)[0]
            except (OSError,http.client.HTTPException):
                code=0
            st=inspect('rt-temp-'+app)['State']
            info.append(f"{app} http {code} exit {st['ExitCode']} oom {st['OOMKilled']}")
        raise RuntimeError('temporary readiness '+', '.join(info))
    code,body=internal_response('127.0.0.1',8081,'/css/admin.css')
    require(code==200 and hashlib.sha256(body).hexdigest()==CSS,'temporary admin layout')
    stop_owned('rt-temp-tls')
    haproxy('rt-temp-tls',RAM,cfg,'host',tls=True)
    return {'temporaryAppsReady':True}


def attach_route(name,root,temp):
    haproxy(name,root,route(temp),'bridge',tls=temp,restart=not temp)
    # Independent upstream checks must pass before advertising the canonical names.
    if temp:
        ip=inspect(name)['NetworkSettings']['Networks']['bridge']['IPAddress']
        wait_for(lambda:all(local_status(ip,p,h) for p,h in APPS.values()),30,'temporary TLS route readiness')
    docker('network','connect','--alias','user-api','--alias','admin-api','--ip','172.29.242.'+('10' if temp else '11'),NET,name)


def verify_final():
    results={}
    for app,(p,h) in APPS.items():
        info=inspect('rt-final-'+app)
        require(info['State']['Running'] and info['Config']['Image']==JRE and
                info['Config']['Labels'].get('rougether.rollout')==RELEASE,'final image or state')
        require(local_status(info['NetworkSettings']['Networks'][NET]['IPAddress'],p,h),'final health')
        jar=next(m for m in info['Mounts'] if m['Destination']=='/app/app.jar')
        require(not jar['RW'] and digest(Path(jar['Source']))==HASHES[app+'.jar'],'final JAR')
        if app=='user-api':
            require('BILLING_COIN_FALLBACK_ENABLED=true' in info['Config']['Env'],'final coin payment flag')
        results[app]={'jar':HASHES[app+'.jar'],'image':info['Image'],'health':200}
    wait_for(lambda:public('final-'+RELEASE),35,'public final origin')
    require(hashlib.sha256(run('curl','-fsS','--max-time','6','https://43.203.93.12:8443/css/admin.css')).hexdigest()==CSS,'public admin CSS')
    return results


def promote():
    cf=config()
    root=BASE/'blue-green'/RELEASE
    root.mkdir(exist_ok=True,parents=True)
    if (root/'committed').exists():
        return verify_final()
    require(public(''),'expected original blue route')
    require(not (root/'promoting').exists(),'previous promotion requires reconciliation')
    ui(root,JARS/'admin-api.jar')
    require(not any(docker('ps','-aq','--filter','name=^/'+name+'$').strip()
                    for name in (TROUTE,FROUTE,*('rt-final-'+a for a in APPS))),'previous candidate present')
    # This recovery runs under the same kernel lock, independently of the Actions runner.
    (root/'promoting').touch()
    run('systemd-run','--quiet','--collect','--on-active=15min','--unit=rt-blue-recovery-'+str(time.time_ns()),
        '--setenv=SSM_Release='+RELEASE,'/usr/bin/flock','-w','100','/run/rougether-deploy.lock',
        '/usr/bin/python3','-B',str(Path(__file__).resolve()),'recover')
    stopped=[]
    try:
        attach_route(TROUTE,RAM,True)
        (root/'opened-at').write_text(now().strftime('%Y-%m-%d %H:%M:%S'))
        for app,old in OLD.items():
            stopped.append(app)
            docker('stop','--time','30',old)
        wait_for(lambda:public('temporary-'+RELEASE),40,'public temporary slot readiness')
        for app in APPS:
            run_app(app,False,root,cf,flags())
        wait_for(lambda:all(local_status('172.29.242.'+str(2+i),p,h) for i,(p,h) in enumerate(APPS.values())),200,'permanent slot readiness')
        attach_route(FROUTE,root,False)
        wait_for(lambda:all(local_status('172.29.242.11',p,h) for p,h in APPS.values()),30,'permanent route readiness')
        stop_owned(TROUTE)
        result=verify_final()
        live=BASE/'serving/blue-green-live'
        pending=live.with_suffix('.pending')
        pending.write_text(RELEASE+'\n')
        os.replace(pending,live)
        (root/'committed').touch()
    except Exception:
        # Once the temporary route is withdrawn restore it before replacing either JVM.
        if stopped and not docker('ps','-q','--filter','name=^/'+TROUTE+'$').strip():
            attach_route(TROUTE,RAM,True)
        stop_owned(FROUTE)
        for app in APPS:
            stop_owned('rt-final-'+app)
        for app in stopped:
            docker('start',OLD[app])
        wait_for(lambda:all(local_status('172.29.242.'+str(2+i),p,h) for i,(p,h) in enumerate(APPS.values())),200,'original slot recovery')
        stop_owned(TROUTE)
        wait_for(lambda:public(''),35,'public original slot recovery')
        (root/'promoting').unlink()
        raise
    return result


def audit():
    root=BASE/'blue-green'/RELEASE
    require((root/'committed').exists(),'release has not committed')
    services=verify_final()
    timestamp=(root/'opened-at').read_text()
    require(re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9:]{8}',timestamp),'cutover timestamp')
    proof=COIN_SQL or Path(__file__).with_name('verify_coin.sql').read_text()
    sql=("SET @opened_at='"+timestamp+"';\n"+proof).encode()
    coin=json.loads(docker('exec','-i','rougether-release-mysql-1','mysql','--defaults-extra-file=/run/release-root.cnf','-N','-B','rougether',data=sql))
    errors={}
    for name in (*OLD.values(),'rt-final-user-api','rt-final-admin-api','rougether-release-batch-1'):
        result=subprocess.run(['docker','logs','--since','1h',name],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        require(result.returncode==0,'application log unavailable')
        errors[name]=sum(bool(re.search(rb'\b(ERROR|FATAL)\b',line)) for line in result.stdout.splitlines())
    return dict(services=services,coin=coin,errorsLastHour=errors,openedAtUtc=timestamp)


def recover():
    root=BASE/'blue-green'/RELEASE
    live=BASE/'serving/blue-green-live'
    if live.exists() and live.read_text().strip()==RELEASE:
        verify_final()
        (root/'committed').touch()
    if (root/'committed').exists() or not (root/'promoting').exists():
        return {'recoveryNeeded':False}
    config()
    # A previous attempt that already restored both original APIs is safe to close.
    old_live=all(inspect(name)['State']['Running'] for name in OLD.values())
    if not old_live and not docker('ps','-q','--filter','name=^/'+TROUTE+'$').strip():
        attach_route(TROUTE,RAM,True)
    stop_owned(FROUTE)
    for app,old in OLD.items():
        stop_owned('rt-final-'+app)
        if not inspect(old)['State']['Running']:
            docker('start',old)
    wait_for(lambda:all(local_status('172.29.242.'+str(2+i),p,h) for i,(p,h) in enumerate(APPS.values())),200,'recovery readiness')
    stop_owned(TROUTE)
    wait_for(lambda:public(''),40,'recovery public origin')
    (root/'promoting').unlink()
    return {'originalRestored':True}


def state():
    root=BASE/'blue-green'/RELEASE
    config()
    if (root/'committed').exists():
        verify_final()
        return {'phase':'committed'}
    require(not (root/'promoting').exists(),'previous promotion has not recovered')
    require(public(''),'original public route missing')
    return {'phase':'original'}


def scrub():
    for name in ['rt-temp-tls',*('rt-temp-'+a for a in APPS)]:
        stop_owned(name)
    if (RAM/'config').exists():
        shutil.rmtree(RAM/'config')
    for name in ('settings.cms','key.pem','tls.pem','flags.json','peer.pem','cert.pem'):
        (RAM/name).unlink(missing_ok=True)
    return {'temporarySettingsRemoved':True}


def release():
    verify_final()
    require(not docker('ps','-aq','--filter','name=^/'+TROUTE+'$').strip(),'temporary route remains')
    stop_owned(DB)
    # The file server has a 15-minute hard timeout and may already have exited.
    if subprocess.run(['systemctl','is-active','--quiet','rt-green-artifacts.service']).returncode==0:
        run('systemctl','stop','rt-green-artifacts.service')
    for name in ('settings.cms','key.pem','tls.pem','flags.json','peer.pem','cert.pem'):
        (RAM/name).unlink(missing_ok=True)
    return {'permanentRouteVerified':True,'temporaryDbListenerRemoved':True}


if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1]=='serve':
        transfer_server()
    else:
        require(re.fullmatch('[a-f0-9]{40}',RELEASE),'invalid release')
        funcs={'setup':setup,'prepare':prepare,'warm':warm,'promote':promote,'audit':audit,'release':release,'recover':recover,'state':state,'scrub':scrub}
        print(json.dumps(funcs[sys.argv[1]]()))
