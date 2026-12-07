#!/usr/bin/env bash
# 개인 AWS에서 운영 앱과 그린 슬롯을 함께 실행할 조건을 읽기 전용으로 점검한다.
set -Eeuo pipefail
token=$(curl --noproxy '*' -fsS --max-time 3 -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' http://169.254.169.254/latest/api/token)
test "$(curl --noproxy '*' -fsS --max-time 3 -H "X-aws-ec2-metadata-token: $token" http://169.254.169.254/latest/meta-data/instance-id)" = EXPECTED_MACHINE

python3 - <<'PREFLIGHT'
import hashlib
import json
import re
from pathlib import Path
import subprocess


def read(*args):
    return subprocess.check_output(args, text=True, timeout=30).strip()


state = Path('/var/lib/rougether-personal-cutover/serving')
selected = (state / 'accepted-writes').read_text()
if selected != (state / 'selection').read_text() or any((state / name).exists() for name in ('sealed', 'sealing')):
    raise RuntimeError('Active writer changed')

project = 'rougether-release'
network = project + '_clients'
current=(state/'blue-green-live').read_text().strip() if (state/'blue-green-live').exists() else None
if current is not None and not re.fullmatch('[a-f0-9]{40}',current):
    raise RuntimeError('Invalid active release')
def app(service):
    if current and service in ('user-api','admin-api'):
        return 'rt-final-'+service
    return project + '-' + service + '-1'

services = {}
for service, (port, url) in {'user-api': (8080, '/api/v1/health'), 'admin-api': (8081, '/admin/health')}.items():
    container = app(service)
    info, = json.loads(read('docker', 'inspect', container))
    labels = info['Config']['Labels']
    expected=(labels.get('rougether.rollout')==current if current else
              labels.get('com.docker.compose.project')==project and labels.get('com.docker.compose.service')==service)
    if not info['State']['Running'] or not expected:
        raise RuntimeError('Unexpected blue slot')
    mount, = [m for m in info['Mounts'] if m['Destination'] == '/app/app.jar']
    if mount['RW']:
        raise RuntimeError('Writable live JAR')
    with open(mount['Source'], 'rb') as stream:
        sha = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            sha.update(chunk)
    status = read('nsenter', '-t', str(info['State']['Pid']), '-n', 'curl', '--noproxy', '*',
                  '--max-time', '5', '-s', '-o', '/dev/null', '-w', '%{http_code}', f'http://127.0.0.1:{port}{url}')
    if status != '200':
        raise RuntimeError('Blue application unhealthy')
    services[service] = {'jarSha256': sha.hexdigest(), 'imageId': info['Image'], 'memoryLimit': info['HostConfig']['Memory']}
    if service == 'user-api':
        values = [v.split('=', 1)[1] for v in info['Config']['Env'] if v.startswith('BILLING_COIN_FALLBACK_ENABLED=')]
        if values not in ([], ['true'], ['false']):
            raise RuntimeError('Unexpected coin billing flag')
        services[service]['coinFallback'] = values[0] if values else 'unset'

sql = "SELECT COUNT(*) FROM flyway_schema_history WHERE version='94' AND success=1"
version = read('docker', 'exec', app('mysql'), 'mysql', '--defaults-extra-file=/run/release-root.cnf', '-N', '-B', 'rougether', '-e', sql)
if version != '1':
    raise RuntimeError('Missing V94 coin reservation migration')
net, = json.loads(read('docker', 'network', 'inspect', network))
addresses = sorted(c['IPv4Address'] for c in net['Containers'].values())
gateways = {}
for c in (app('gateway'), 'rougether-operator-https'):
    info, = json.loads(read('docker', 'inspect', c))
    if not info['State']['Running'] or network not in info['NetworkSettings']['Networks']:
        raise RuntimeError('Gateway not attached to production network')
    gateways[c] = {'imageId': info['Image'], 'caddyVersion': read('docker', 'exec', c, 'caddy', 'version').split()[0]}

available = int(next(line.split()[1] for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith('MemAvailable:'))) * 1024
print(json.dumps({'services': services, 'gateways': gateways, 'clientAddresses': addresses,
                  'availableMemoryBytes': available, 'migration94': True}))
PREFLIGHT
