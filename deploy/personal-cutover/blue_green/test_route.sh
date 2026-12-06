#!/usr/bin/env bash
# 격리한 Docker 네트워크에서 기존 Caddy의 서비스 이름으로 전환과 복귀를 검증한다.
set -Eeuo pipefail
prefix="rougether-bg-test-$$"
work=$(mktemp -d)
caddy=caddy@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0
haproxy=haproxy@sha256:7816a9801a6846b912bc37e48529808e2fa87c3c47992441940f68e393ebcfeb
cleanup() {
  for service in edge switch green blue; do docker rm -f "$prefix-$service" >/dev/null 2>&1 || true; done
  docker network rm "$prefix" "$prefix-stage" >/dev/null 2>&1 || true
  rm -f "$work/blue" "$work/green" "$work/edge" "$work/haproxy.cfg"
  rmdir "$work"
}
trap cleanup EXIT
docker network create --internal "$prefix" >/dev/null
docker network create --internal "$prefix-stage" >/dev/null
for color in blue green; do
  cat > "$work/$color" <<CADDY
{
  admin off
}
:8080 {
  respond "$color"
}
CADDY
  alias="$color"
  net="$prefix-stage"
  if [[ "$color" == blue ]]; then alias=user-api; net="$prefix"; fi
  docker run -d --name "$prefix-$color" --network "$net" --network-alias "$alias" \
    -v "$work/$color:/etc/caddy/Caddyfile:ro" "$caddy" >/dev/null
done
cat > "$work/edge" <<'CADDY'
{
  admin off
}
:8080 {
  reverse_proxy user-api:8080
}
CADDY
docker run -d --name "$prefix-edge" --network "$prefix" \
  -v "$work/edge:/etc/caddy/Caddyfile:ro" "$caddy" >/dev/null
probe() { docker exec "${2:-$prefix-edge}" wget -q -T 2 -O - "http://${1:-127.0.0.1}:8080/"; }
wait_value() {
  for attempt in {1..20}; do
    if [[ "$(probe "${2:-127.0.0.1}" "${3:-$prefix-edge}" 2>/dev/null)" == "$1" ]]; then return 0; fi
    sleep 1
  done
  return 1
}
wait_value blue
cat > "$work/haproxy.cfg" <<CFG
defaults
  mode http
  timeout connect 2s
  timeout client 10s
  timeout server 10s
listen app
  bind :8080
  server green $prefix-green:8080 check
CFG
docker run -d --name "$prefix-switch" --network "$prefix-stage" \
  -v "$work/haproxy.cfg:/usr/local/etc/haproxy/haproxy.cfg:ro" "$haproxy" >/dev/null
# Confirm the routing proxy independently before retiring the previous app.
wait_value green "$prefix-switch" "$prefix-green"
docker network connect --alias user-api "$prefix" "$prefix-switch"
wait_value green "$prefix-switch"
docker stop "$prefix-blue" >/dev/null
wait_value green
docker start "$prefix-blue" >/dev/null
wait_value blue "$prefix-blue"
docker stop "$prefix-switch" >/dev/null
wait_value blue
echo 'PASS blue -> green -> blue through the original Caddy'
