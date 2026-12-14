# 운영 DB 일일 S3 백업

운영 MySQL(`rougether` 스키마)을 매일 한 번 논리 덤프해 백업 전용 S3 버킷에 올립니다. 2026-12-14 이전에는 운영 DB 사본이 서버 디스크와 11/29 이관 덤프뿐이었습니다.

## 구성

- 실행 위치: 운영 서버(Lightsail `rougether-fallback-stage`)의 `/usr/local/sbin/rougether-db-backup`. 이 폴더의 `rougether-db-backup`과 같은 파일입니다.
- 일정: `/etc/cron.d/rougether-db-backup`이 매일 19:00 UTC(04:00 KST)에 실행합니다. 출력은 `/var/log/rougether-db-backup.log`에 쌓입니다.
- 덤프: `docker exec rougether-release-mysql-1 mysqldump --single-transaction`. InnoDB 스냅샷 읽기라 잠금이나 서비스 중단이 없습니다. 2026-12-14 첫 실행은 10초, 압축 후 약 20MB였습니다.
- 검증: 올리기 전에 gzip 무결성, 최소 크기(1MiB), 덤프 종료 표식(`Dump completed`)을 확인합니다. 하나라도 어긋나면 올리지 않고 0이 아닌 코드로 끝납니다.
- 업로드: `curl --aws-sigv4`로 올립니다. 서버에 AWS CLI를 설치하지 않습니다. 본문 SHA-256을 `x-amz-content-sha256`으로 보내므로 S3가 받은 내용이 다르면 거부합니다.
- 결과 기록: 마지막 성공은 `/var/lib/rougether-db-backup/last-success`에 `시각 바이트수 sha256 s3경로` 한 줄로 남습니다.
- 실패 알림: 0이 아닌 코드로 끝나면 user-api 운영 알림과 같은 Webex 방으로 `[DEV] db-backup ERROR` 메시지를 보냅니다. 봇 토큰과 방 ID는 복사해 두지 않고, 실행 시점에 `rt-final-user-api` 컨테이너의 설정(`/run/rougether/config/OPERATIONS_WEBEX_*`)에서 읽습니다. 환경 표기(`[DEV]`)는 user-api와 같은 `ROUGETHER_ENVIRONMENT` 값을 따릅니다(컨테이너 환경 변수, 설정 파일 순으로 찾고 없으면 `dev`). 알림 전송이 실패해도 백업의 종료 코드는 그대로입니다.

알림을 시험하려면 없는 컨테이너를 가리켜 실패를 유도합니다. 이 실행은 `last-success`를 바꾸지 않습니다.

```bash
ROUGETHER_DB_BACKUP_CONTAINER=rougether-db-backup-alert-test-missing \
ROUGETHER_DB_BACKUP_ALERT_NOTE="alert test, please ignore" \
  /usr/local/sbin/rougether-db-backup
```

## AWS 리소스

- 버킷 `rougether-personal-940482450790-db-backups` (서울). 공개 차단 4종, SSE-S3 암호화, 버전 관리 사용.
- 수명 주기(`bucket-lifecycle.json`): `db/` 아래 객체는 30일 뒤 만료, 이전 판도 30일 뒤 삭제.
- 버킷 정책(`bucket-policy.json`): TLS가 아닌 요청 거부.
- 서버 역할 `RougetherPersonalStageSsmAgent`의 인라인 정책 `DbBackupPutOnly`(`host-role-policy.json`): 이 버킷 `db/*`에 `s3:PutObject`만 허용합니다. 읽기와 삭제 권한이 없어, 서버가 침해돼도 기존 백업을 읽거나 지울 수 없습니다. 같은 키로 덮어써도 버전 관리 때문에 이전 판이 남습니다.

객체 키는 `db/YYYY/MM/rougether-YYYYMMDDTHHMMSSZ.sql.gz`입니다.

## 설치

서버에서 root로 실행합니다.

```bash
install -o root -g root -m 0700 rougether-db-backup /usr/local/sbin/rougether-db-backup
install -d -o root -g root -m 0700 /var/lib/rougether-db-backup
cat > /etc/cron.d/rougether-db-backup <<'CRON'
# 매일 19:00 UTC(04:00 KST) 운영 DB 덤프를 백업 전용 S3 버킷으로 올린다.
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
0 19 * * * root /usr/local/sbin/rougether-db-backup >> /var/log/rougether-db-backup.log 2>&1
CRON
chmod 0644 /etc/cron.d/rougether-db-backup
```

스크립트를 고치면 서버의 파일도 다시 설치해야 합니다. 배포 파이프라인이 자동으로 반영하지 않습니다.

## 복원

운영자 계정(버킷 읽기 권한 필요)으로 받아서 복원합니다. 덤프에 `CREATE DATABASE`와 `USE`가 들어 있어 스키마를 따로 만들 필요가 없습니다.

```bash
aws s3 cp s3://rougether-personal-940482450790-db-backups/db/2026/12/<파일명> .
gunzip -c <파일명> | mysql --defaults-extra-file=<client.cnf>
```

운영 DB에 바로 덮어쓰지 말고, 빈 MySQL 8.4 인스턴스에 먼저 복원해 테이블 수(2026-12-14 기준 116개)와 최근 데이터를 확인합니다.

## 알려진 한계

- 알림은 스크립트가 실행돼서 실패했을 때만 갑니다. 서버가 꺼졌거나 cron이 돌지 않아 백업이 아예 시작되지 않은 경우는 알 수 없습니다. 이때는 `last-success`의 날짜와 버킷의 최신 객체로만 드러납니다.
- user-api 컨테이너가 내려가 있으면 Webex 설정을 읽지 못해 알림이 가지 않습니다. 이 경우 로그에 `alert not sent`가 남습니다.
- 하루 한 번이라 최대 24시간치가 빠질 수 있습니다. 서버의 binlog(3일 보관)는 같은 디스크에 있어 디스크 장애에는 도움이 되지 않습니다.
- 올리기 전 클라이언트 측 암호화는 하지 않습니다. 버킷의 서버 측 암호화와 접근 제한에 의존합니다.
- 실제 복원 시험은 아직 하지 않았습니다. S3에 올라간 첫 덤프의 해시 일치와 테이블 수(116개)까지만 확인했습니다.
- 일정은 systemd 타이머가 아니라 cron입니다.
