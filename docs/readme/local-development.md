# 로컬 실행 가이드

JDK 25와 Docker Compose를 준비하고 저장소 루트에서 Gradle Wrapper를 실행한다.

```bash
git clone https://github.com/TripleS-soma/rougether-server.git
cd rougether-server
docker compose up -d mysql
docker compose logs --tail=30 mysql
```

MySQL 8.4가 기동되면 사용자 API의 기본 `local` 프로필이 `localhost:3306/rougether`에 접속해 Flyway를 적용한다. [Compose 설정](../../compose.yml) · [사용자 API 로컬 설정](../../user-api/src/main/resources/application-local.yml)

```bash
./gradlew :user-api:bootRun
```

다른 터미널에서 헬스 응답에 `rougether-user-api`와 상태 `ok`가 있는지 확인한다.

```bash
curl --fail http://localhost:8080/api/v1/health
```

| 실행 대상 | 별도 터미널에서 실행 | 로컬 주소와 데이터 |
|---|---|---|
| 사용자 API | `./gradlew :user-api:bootRun` | [Swagger UI](http://localhost:8080/swagger-ui/index.html), 기본 프로필은 MySQL |
| 관리자 웹/API | `./gradlew :admin-api:bootRun` | [관리자 헬스](http://localhost:8081/admin/health), 기본 설정은 별도 H2 메모리 DB |
| 배치 | `./gradlew :batch:bootRun` | [배치 헬스](http://localhost:8082/actuator/health), 로컬 MySQL에 연결해 예약 작업 수행 |

| 외부 연동 | 설정 |
|---|---|
| 다른 MySQL | `DB_URL`, `DB_USERNAME`, `DB_PASSWORD`를 설정하고 `--args='--spring.profiles.active=mysql'`로 실행 |
| 관리자와 MySQL 공유 | 사용자 API로 먼저 마이그레이션한 뒤 관리자에 같은 세 변수와 `ADMIN_ORIGIN_SECRET` 설정 |
| Firebase 발송 | `FIREBASE_CREDENTIALS_PATH`에 자격 증명 파일 경로 지정 |

[환경변수 예시](../../.env.example) · [관리자 설정](../../admin-api/src/main/resources/application.yml) · [배치 설정](../../batch/src/main/resources/application.yml)

앱은 `Ctrl+C`로 종료하고 MySQL은 `docker compose stop mysql`로 정지하면 데이터를 보존할 수 있다.

### 처음 실행할 때의 데이터

빈 DB의 테이블과 기본 데이터는 Flyway가 만들고, 추가 시드 스크립트는 로그인한 관리자 API의 DB에 기록한다. [마이그레이션](../../domain/src/main/resources/db/migration) · [시드 데이터](../../deploy/seed) · [아이템 슬롯 적재](../../deploy/scripts/seed-item-slots.sh)

`./qa/k6/run-local.sh smoke`는 임시 MySQL에 루틴과 투두를 만들어 완료, 오늘 목록 반영, 취소, 삭제까지 한 번 수행한다. [실행 조건](../../qa/k6/README.md) · [부하 실험 데이터 준비](../../qa/scale/seed/README.md)

### 사용자 API까지 Docker에서 실행하기

호스트의 8080 포트를 비우고 CI와 같은 [런타임 Dockerfile](../../Dockerfile.runtime)로 API 이미지를 만들어 MySQL의 Compose 네트워크에 연결한다.

```bash
./gradlew :user-api:bootJar
mkdir -p build/readme-image/jars/user-api
cp user-api/build/libs/user-api-0.0.1-SNAPSHOT.jar build/readme-image/jars/user-api/app.jar
docker build -f Dockerfile.runtime --build-arg APP_MODULE=user-api \
  -t rougether-user-api:local build/readme-image
db_network=$(docker inspect --format '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}}{{end}}' "$(docker compose ps -q mysql)")
docker run --rm --name rougether-local-api --network "$db_network" \
  -p 127.0.0.1:8080:8080 \
  -e 'DB_URL=jdbc:mysql://mysql:3306/rougether?serverTimezone=Asia/Seoul&characterEncoding=UTF-8' \
  rougether-user-api:local
```

DB 계정을 바꿨다면 `docker run`에 `-e DB_USERNAME -e DB_PASSWORD`를 추가한다.

다른 터미널에서 헬스를 확인한 뒤 `docker stop rougether-local-api`로 종료한다.

| 처음 실행할 때 보이는 증상 | 확인할 지점 |
|---|---|
| 3306 또는 8080 포트가 이미 사용 중 | `docker compose ps`와 호스트의 MySQL·API 프로세스를 확인한다. 같은 API를 호스트와 컨테이너에서 동시에 실행하려면 호스트 쪽 포트를 변경한다. |
| `Communications link failure` 또는 DB 연결 거부 | `docker compose logs --tail=30 mysql`로 DB 기동 완료를 확인한다. 호스트 JVM은 `localhost`, 같은 Compose 네트워크의 앱 컨테이너는 `mysql`을 사용한다. |
| 사용자 API와 관리자에서 데이터가 다르게 보임 | 각 앱의 프로필과 JDBC URL을 대조한다. 공유 MySQL에서는 사용자 API가 먼저 스키마를 만들고 관리자 `mysql` 프로필이 검증한다. |
| Testcontainers가 Docker 환경을 찾지 못함 | `docker info`와 현재 Docker context를 확인한 뒤 실패한 테스트를 다시 실행한다. |
