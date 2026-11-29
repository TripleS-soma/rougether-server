#!/usr/bin/env bash
# 기존 운영자 HTTPS 컨테이너에만 적용한다. 애플리케이션 계정, 세션과 사용자 API는 유지한다.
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
listener=rougether-operator-https
config="$base/operator-https/Caddyfile"
test -f "$config" && test ! -L "$config"
docker inspect "$listener" | python3 -c 'import json,sys
c,=json.load(sys.stdin)
assert c["State"]["Running"] and c["Config"]["Labels"]["rougether.operator-listener"]
assert c["Config"]["Image"]=="caddy@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0"
m,=[m for m in c["Mounts"] if m["Destination"]=="/etc/caddy/Caddyfile"]
assert m["Source"]==sys.argv[1] and not m["RW"]' "$config"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp "$config" "$work/previous"
cat > "$work/next" <<'CADDY'
{
    admin off
    default_sni 43.203.93.12
    auto_https disable_redirects
}
https://43.203.93.12:8443 {
    tls {
        issuer acme {
            dir https://acme-v02.api.letsencrypt.org/directory
            profile shortlived
            disable_tlsalpn_challenge
        }
    }
    route {
        @diagnostics path /actuator /actuator/* /internal /internal/* /admin/health /admin/health/*
        respond @diagnostics 404
        header Cache-Control "no-store"
        reverse_proxy admin-api:8081 {
            header_up -Forwarded
            header_up X-Rougether-Viewer-Ip {http.request.remote.host}
            header_up X-Rougether-Admin-Origin {env.ROUGETHER_ADMIN_ORIGIN}
        }
    }
}
CADDY
docker exec -i "$listener" caddy adapt --config - --adapter caddyfile < "$work/next" >/dev/null
if ! cmp -s "$config" "$work/next"; then
    # 개별 파일을 bind mount 하므로 같은 inode에 적용한다.
    trap 'cat "$work/previous" > "$config"; docker restart "$listener" >/dev/null' ERR
    cat "$work/next" > "$config"
    docker restart "$listener" >/dev/null
fi
url=https://43.203.93.12:8443
probe=(curl --noproxy '*' --max-time 4 --connect-to "43.203.93.12:8443:$ip:8443" -sS)
for attempt in {1..15}; do
    if status=$("${probe[@]}" -o /dev/null -w '%{http_code}' "$url/login" 2>/dev/null) && [[ "$status" == 200 ]]; then break; fi
    sleep 1
done
test "$status" = 200
for path in /users /admin/user-activities; do
    result=$("${probe[@]}" -o /dev/null -w '%{http_code} %{redirect_url}' "$url$path")
    test "$result" = "302 $url/login"
done
test "$("${probe[@]}" -o /dev/null -w '%{http_code}' "$url/actuator/info")" = 404
test "$(curl -fsS --max-time 5 -o /dev/null -w '%{http_code}' https://43.203.93.12/api/v1/health)" = 200
trap - ERR
printf '{"login":200,"anonymousUsers":302,"anonymousAdminApi":302,"diagnostics":404,"userHealth":200}\n'
