#!/bin/bash
# 빈 임시 서버. 앱 설정과 배포 인증서 개인키는 사용자 데이터에 넣지 않는다.
set -eu
umask 077
exec 9>/run/rougether-deploy.lock
flock -w 60 9
systemctl disable --now ssh.socket ssh.service 2>/dev/null || true
swapoff -a
test "$(wc -l < /proc/swaps)" -eq 1
install -d -m 0700 /run/rougether-green
test "$(findmnt -n -o FSTYPE -T /run/rougether-green)" = tmpfs
export DEBIAN_FRONTEND=noninteractive
apt-get -o Acquire::Retries=3 update -qq
apt-get -o Acquire::Retries=3 install -y --no-install-recommends docker.io openssl curl
systemctl enable --now docker
docker pull eclipse-temurin@sha256:f9e65324a37f28209ce7dd0e5149a7aa954520ed936fb87813cf6ded2400a112 >/dev/null
snap list amazon-ssm-agent >/dev/null 2>&1 || snap install amazon-ssm-agent --classic
systemctl stop snap.amazon-ssm-agent.amazon-ssm-agent.service
/snap/amazon-ssm-agent/current/amazon-ssm-agent -register -code ACTIVATION_CODE_VALUE -id ACTIVATION_ID_VALUE -region ap-northeast-2 >/dev/null 2>&1
systemctl start snap.amazon-ssm-agent.amazon-ssm-agent.service
