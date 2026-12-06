"""개인 서울 AWS의 빈 배포용 호스트를 준비한다. 운영 앱은 별도 승인 단계에서 시작한다."""
import datetime as dt
import ipaddress
import json
from pathlib import Path
import re
import shlex
import time

import boto3
from botocore.exceptions import ClientError

REGION = 'ap-northeast-2'
ACCOUNT = '940482450790'
PRIMARY = 'rougether-fallback-stage'
TEMP = 'rougether-deploy-green'
ROLE = 'RougetherPersonalStageSsmAgent'
TAGS = {'Project': 'Rougether', 'Purpose': 'TransientBlueGreen'}


def tags(values):
    return [{'key': k, 'value': v} for k, v in values.items()]


def check_instance(instance, release):
    labels = {t['key']: t['value'] for t in instance['tags']}
    if (instance['name'] != TEMP or instance['bundleId'] != 'medium_3_0'
            or instance['location']['availabilityZone'] != REGION + 'a'
            or not all(labels.get(k) == v for k, v in {**TAGS, 'Release': release}.items())):
        raise RuntimeError('다른 Lightsail 자원을 발견했습니다. 이 자원은 수정할 수 없습니다.')


def optional_instance(lightsail):
    try:
        return lightsail.get_instance(instanceName=TEMP)['instance']
    except ClientError as exc:
        if exc.response['Error']['Code'] != 'NotFoundException':
            raise
        return None


def register_script(activation):
    source = Path(__file__).with_name('temporary_boot.sh').read_text()
    return source.replace('ACTIVATION_ID_VALUE', shlex.quote(activation['ActivationId'])).replace(
        'ACTIVATION_CODE_VALUE', shlex.quote(activation['ActivationCode']))


def prepare(session, release, clock=time):
    if not re.fullmatch('[a-f0-9]{40}', release):
        raise ValueError('잘못된 릴리스 커밋')
    if session.client('sts').get_caller_identity()['Account'] != ACCOUNT:
        raise RuntimeError('개인 AWS 계정 확인 실패')
    ls = session.client('lightsail')
    ssm = session.client('ssm')
    primary = ls.get_instance(instanceName=PRIMARY)['instance']
    if primary['privateIpAddress'] != '172.26.10.189' or primary['state']['name'] != 'running':
        raise RuntimeError('운영 호스트 확인 실패')
    instance = optional_instance(ls)
    if instance:
        check_instance(instance, release)
    else:
        # 단 한 번만 쓸 수 있는 SSM 등록 코드. 인증 정보나 사용자 데이터를 제공하지 않는다.
        activation = ssm.create_activation(
            DefaultInstanceName=TEMP, IamRole=ROLE, RegistrationLimit=1,
            ExpirationDate=dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=25))
        ls.create_instances(instanceNames=[TEMP], availabilityZone=REGION+'a', blueprintId='ubuntu_24_04',
                                bundleId='medium_3_0', ipAddressType='ipv4',
                                tags=tags({**TAGS, 'Release': release, 'Activation': activation['ActivationId']}),
                                userData=register_script(activation))
    for _ in range(90):
        instance = optional_instance(ls)
        if instance:
            check_instance(instance, release)
            if instance['state']['name'] == 'running':
                break
        clock.sleep(4)
    else:
        raise RuntimeError('임시 서버 부팅 제한시간 초과')
    # Lightsail 기본 공개 SSH 규칙을 포함하여 모든 공개 포트를 닫는다.
    ls.put_instance_public_ports(instanceName=TEMP, portInfos=[])
    for _ in range(30):
        ports = ls.get_instance_port_states(instanceName=TEMP)['portStates']
        if not any(p['state']=='open' for p in ports):
            break
        clock.sleep(2)
    else:
        raise RuntimeError('임시 서버 공개 방화벽이 닫히지 않았습니다')
    activation_id = next(t['value'] for t in instance['tags'] if t['key']=='Activation')
    private = ipaddress.IPv4Address(instance['privateIpAddress'])
    if private not in ipaddress.IPv4Network('172.26.0.0/16') or str(private) == primary['privateIpAddress']:
        raise RuntimeError('임시 서버 사설 주소가 예상 범위 밖입니다')
    machine = instance['supportCode'].split('/')[-1]
    if not re.fullmatch(r'i-[a-f0-9]{17}', machine):
        raise RuntimeError('임시 서버 식별 실패')
    for _ in range(110):
        nodes = ssm.describe_instance_information(Filters=[{'Key':'ActivationIds','Values':[activation_id]}])['InstanceInformationList']
        if len(nodes) == 1 and nodes[0]['PingStatus']=='Online':
            node = nodes[0]
            if (node['IPAddress'] != str(private) or node['IamRole'] != ROLE or
                    not re.fullmatch(r'mi-[a-f0-9]{17}', node['InstanceId'])):
                raise RuntimeError('등록된 임시 노드 식별 불일치')
            return dict(instance=TEMP, release=release, privateIp=str(private), machine=machine, node=node['InstanceId'])
        clock.sleep(5)
    raise RuntimeError('임시 노드 등록 제한시간 초과')


if __name__ == '__main__':
    import os
    receipt=prepare(boto3.Session(region_name=REGION),os.environ['GITHUB_SHA'])
    Path('temporary-green-host.json').write_text(json.dumps(receipt)+'\n')
