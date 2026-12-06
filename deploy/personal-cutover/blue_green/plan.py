"""Render the green network plan from the reviewed preflight receipt without contacting the host."""
import ipaddress
import json
from pathlib import Path
import re
import sys

USER_BLUE = '8ae9387d6b4c8bb0741a058170c43c15518db6c00116c03fc77d4dfb91f094a2'
ADMIN_BLUE = '2d0f2b7b33cd00ad7201ae2a7504f9c94c363374e915a27f900bbeeb0a92677b'
USER_IP = '172.29.242.8'
ADMIN_IP = '172.29.242.9'
PRIVATE_IP = '172.26.10.189'
DB_PORT = 13306


def check(receipt):
    if receipt['migration94'] is not True:
        raise ValueError('V94 required')
    apps = receipt['services']
    for service, sha in [('user-api', USER_BLUE), ('admin-api', ADMIN_BLUE)]:
        app = apps[service]
        if app['jarSha256'] != sha or int(app['memoryLimit']) <= 0:
            raise ValueError('Unexpected active ' + service)
    if apps['user-api']['coinFallback'] == 'false':
        raise ValueError('Operator explicitly disabled coin billing')
    usage = sum(apps[name]['memoryLimit'] for name in ('admin-api', 'user-api'))
    if receipt['availableMemoryBytes'] < usage + 256 * 1024**2:
        raise ValueError('Insufficient headroom for concurrent blue and green JVMs')
    occupied = {str(ipaddress.ip_interface(addr).ip) for addr in receipt['clientAddresses']}
    if occupied & {USER_IP, ADMIN_IP}:
        raise ValueError('Green client address already occupied')


def db_config():
    return f'''global
  maxconn 128
defaults
  mode tcp
  timeout connect 4s
  timeout client 15m
  timeout server 15m
frontend green_database
  bind {PRIVATE_IP}:{DB_PORT}
  tcp-request connection reject if !{{ src {USER_IP} {ADMIN_IP} }}
  default_backend database
backend database
  server mysql 172.29.243.2:3306
'''


def route_config(revision):
    if not re.fullmatch('[0-9a-f]{40}', revision):
        raise ValueError('Invalid release SHA')
    return f'''global
  maxconn 2048
defaults
  mode http
  timeout connect 3s
  timeout client 60s
  timeout server 60s
  timeout tunnel 1h
listen user_api
  bind :8080
  option httpchk GET /api/v1/health
  http-check expect status 200
  http-response set-header X-Rougether-Release {revision}
  server green {USER_IP}:8080 check
listen admin_api
  bind :8081
  option httpchk GET /admin/health
  http-check expect status 200
  http-response set-header X-Rougether-Release {revision}
  server green {ADMIN_IP}:8081 check
'''


if __name__ == '__main__':
    receipt, revision, output = sys.argv[1:]
    check(json.loads(Path(receipt).read_text()))
    destination = Path(output)
    destination.mkdir(mode=0o700, exist_ok=False)
    (destination / 'green-db.cfg').write_text(db_config())
    (destination / 'green-edge.cfg').write_text(route_config(revision))
