#!/usr/bin/env bash
# 사용자 게이트웨이를 재시작하지 않고 현재 운영자 네트워크에만 별도 HTTPS 리스너를 제공한다.
set -Eeuo pipefail
umask 077
exec 9>/run/rougether-deploy.lock
flock -w 45 9
meta=http://169.254.169.254/latest
token=$(curl --noproxy '*' -fsS --max-time 3 -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' "$meta/api/token")
metadata() { curl --noproxy '*' -fsS --max-time 3 -H "X-aws-ec2-metadata-token: $token" "$meta/meta-data/$1"; }
test "$(metadata instance-id)" = EXPECTED_MACHINE
ip=$(metadata local-ipv4)
base=/var/lib/rougether-personal-cutover
state="$base/serving"
test -s "$state/accepted-writes"
cmp -s "$state/selection" "$state/accepted-writes"
test ! -e "$state/sealing" && test ! -e "$state/sealed"
test "$(curl -fsS -o /dev/null -w '%{http_code}' --max-time 5 https://43.203.93.12/api/v1/health)" = 200
python3 - "$ip" "$SSM_OperatorCidr" <<'PY'
import ipaddress,sys
host=ipaddress.IPv4Address(sys.argv[1])
operator=ipaddress.IPv4Network(sys.argv[2], strict=True)
assert host.is_private and operator.prefixlen==32 and operator.network_address.is_global
PY
gateway=$(docker ps -q --filter label=com.docker.compose.project=rougether-release --filter label=com.docker.compose.service=gateway)
test -n "$gateway"
image=$(docker inspect "$gateway" | python3 -c 'import json,sys;print(json.load(sys.stdin)[0]["Config"]["Image"])')
test "$image" = caddy@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0
mount_at() {
    docker inspect "$gateway" | python3 -c 'import json,sys
m,=[v for v in json.load(sys.stdin)[0]["Mounts"] if v["Destination"]==sys.argv[1]]
print(m[sys.argv[2]])' "$1" "$2"
}
admin_config=$(mount_at /etc/caddy/admin.Caddyfile Source)
origin_file=$(mount_at /run/rougether-admin-origin Source)
storage=$(mount_at /data Name)
test "$storage" = rougether-rehearsal_stage-tls
test -s "$admin_config" && test -s "$origin_file"
# 기존 배포에서 검증한 관리자 CIDR 검사와 원본 헤더 교체 규칙을 재사용한다.
grep -Fq '@operator remote_ip {$ADMIN_ALLOWED_CIDRS:127.0.0.1/32}' "$admin_config"
app=rougether-operator-https
directory="$base/operator-https"
install -d -m 0700 "$directory"
cat > "$directory/Caddyfile" <<'CADDY'
{
    admin off
    default_sni 43.203.93.12
    auto_https disable_redirects
}
import /etc/caddy/admin.Caddyfile
CADDY
chmod 0444 "$directory/Caddyfile"
if docker container inspect "$app" >/dev/null 2>&1; then
    docker inspect "$app" | python3 -c 'import json,sys
c,=json.load(sys.stdin)
assert c["Config"]["Labels"]["rougether.operator-listener"]==sys.argv[1] and c["State"]["Running"]' "$SSM_OperatorCidr"
else
    docker run -d --pull never --name "$app" --restart unless-stopped \
        --label "rougether.operator-listener=$SSM_OperatorCidr" \
        --network rougether-release_clients --ip 172.29.242.14 --publish "$ip:8443:8443/tcp" \
        --read-only --cap-drop ALL --security-opt no-new-privileges --memory 96m \
        --log-driver local --log-opt max-size=4m --log-opt max-file=2 --tmpfs /tmp --tmpfs /config \
        --mount "type=bind,src=$directory/Caddyfile,dst=/etc/caddy/Caddyfile,readonly" \
        --mount "type=bind,src=$admin_config,dst=/etc/caddy/admin.Caddyfile,readonly" \
        --mount "type=bind,src=$origin_file,dst=/run/rougether-admin-origin,readonly" \
        --mount "type=volume,src=$storage,dst=/data" -e "ADMIN_ALLOWED_CIDRS=$SSM_OperatorCidr" \
        --entrypoint /bin/sh "$image" -ec \
        'export ROUGETHER_ADMIN_ORIGIN="$(cat /run/rougether-admin-origin)"; test -n "$ROUGETHER_ADMIN_ORIGIN"; exec caddy run --config /etc/caddy/Caddyfile --adapter caddyfile' >/dev/null
fi
# 호스트에서 도착한 요청은 운영자의 /32가 아니므로 TLS 확인 후 403을 받아야 한다.
for attempt in {1..15}; do
    code=$(curl -s --max-time 3 --noproxy '*' --connect-to "43.203.93.12:8443:$ip:8443" -o /dev/null -w '%{http_code}' https://43.203.93.12:8443/users) || true
    if [[ "$code" == 403 ]]; then
        printf '{"operatorListener":true,"untrustedStatus":403}\n'
        exit 0
    fi
    sleep 1
done
exit 1
