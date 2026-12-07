"""승인 환경에서만 실행한다. 명령 출력은 검증된 영수증 또는 단계 이름만 기록한다."""
import json
import os
import time
from pathlib import Path
from commands import canonical, document, SOURCE, TEMP, TARGETS
from temporary_host import check_instance


def checked_targets(session):
    assert session.client('sts').get_caller_identity()['Account']=='940482450790'
    ls=session.client('lightsail')
    for target,name in [(SOURCE,'rougether-fallback-stage'),(TEMP,'rougether-deploy-green')]:
        obj=ls.get_instance(instanceName=name)['instance']
        assert obj['state']['name']=='running' and obj['privateIpAddress']==target[2] and obj['supportCode'].endswith('/'+target[1])
        if target==TEMP:
            check_instance(obj,'910926a0ed2e59ed1e7a059521c8282b98bb3f6c')
            assert not any(p['state']=='open' for p in ls.get_instance_port_states(instanceName=name)['portStates'])
        ssm=session.client('ssm')
        node,=ssm.describe_instance_information(Filters=[{'Key':'InstanceIds','Values':[target[0]]}])['InstanceInformationList']
        assert node['IPAddress']==target[2] and node['PingStatus']=='Online'


def run_step(ssm,step,**params):
    name,raw=document(step)
    stored=ssm.get_document(Name=name,DocumentVersion='1',DocumentFormat='JSON')
    assert canonical(stored['Content'])==canonical(raw)
    node=TARGETS[step][0]
    result=ssm.send_command(InstanceIds=[node],DocumentName=name,DocumentVersion='1',
        TimeoutSeconds=120,Parameters={k:[v] for k,v in dict(params,Release=os.environ['GITHUB_SHA']).items()},
        Comment='Rougether protected production '+step)
    cmd=result['Command']['CommandId']
    print(step,cmd,flush=True)
    for _ in range(190):
        time.sleep(5)
        try:
            inv=ssm.get_command_invocation(CommandId=cmd,InstanceId=node)
        except ssm.exceptions.InvocationDoesNotExist:
            continue
        if inv['Status'] in ('Pending','InProgress','Delayed'):
            continue
        if inv['Status']!='Success':
            # Exception type and our static diagnostics are useful; never forward arbitrary logs.
            import re
            errors=re.findall(r'^RuntimeError: ([a-zA-Z0-9 .:()_-]{1,128})$',inv.get('StandardErrorContent',''),re.M)
            raise RuntimeError(f'{step} {inv["Status"]} '+(errors[-1] if errors else 'see private invocation'))
        return json.loads(inv['StandardOutputContent'])
    raise TimeoutError(step)


def main():
    import boto3
    assert os.environ['GITHUB_REPOSITORY']=='TripleS-soma/rougether-server'
    assert os.environ['GITHUB_REF']=='refs/heads/codex/personal-cutover-ready-1129'
    sess=boto3.Session(region_name='ap-northeast-2')
    checked_targets(sess)
    ssm=sess.client('ssm')
    if run_step(ssm,'state')['phase']=='original':
        temp=run_step(ssm,'setup')
        source=run_step(ssm,'prepare',Peer=temp['peer'])
        run_step(ssm,'warm',Peer=source['peer'],Digest=source['sha'])
        run_step(ssm,'promote')
    receipt=run_step(ssm,'audit')
    receipt.update(run_step(ssm,'release'))
    receipt.update(run_step(ssm,'scrub'))
    Path('personal-rollout.json').write_text(json.dumps(receipt)+'\n')
    print(json.dumps(receipt),flush=True)


if __name__=='__main__':
    main()
