# 루게더 | 소셜 루틴 앱 백엔드

오늘의 할 일을 마치면 코인과 방 성장 포인트를 받고, 같은 집에 사는 회원들과 공동 미션을 수행한다.

[모바일 앱](https://github.com/TripleS-soma/rougether-mobile) · [서비스 명세](https://github.com/TripleS-soma/rougether-spec) · [로컬 실행](#로컬에서-실행하기)

## 서비스 구성

서울 Lightsail에서 사용자 API, 관리자 API, 배치가 MySQL을 공유하며 사진은 S3에 저장한다.

![모바일 앱과 운영자는 각각 사용자 API와 관리자 API로 접속하고 두 API와 배치는 MySQL을 공유한다.](docs/readme/figures/production.svg)

| 코드 | 역할 |
|---|---|
| [user-api](user-api), [admin-api](admin-api), [batch](batch) | Java 25와 Spring Boot로 실행하는 모바일 API, 관리자 웹, 예약 작업 |
| [domain](domain), [common](common), [infra](infra) | JPA 엔티티와 저장소, Flyway 마이그레이션, 공통 규칙과 외부 연동 |
| [furniture-application](furniture-application), [AI Lambda](furniture-lambda-ai), [제어 Lambda](furniture-lambda-control) | 사진을 가구로 바꾸는 작업의 실행, 상태 기록과 생성권 정산 |
| [ai-service](ai-service), [ai-user-worker](ai-user-worker) | 내부 AI 요청을 받는 FastAPI 서비스와 AI 계정용 워커 |

## 주요 기능과 API

| 회원이 하는 일 | 대표 요청 |
|---|---|
| 오늘 할 일을 보고 완료하기 | `GET /api/v1/today`, `POST /api/v1/todos/{id}/complete` |
| 방을 꾸미고 집 미션에 기여하기 | `PUT /api/v1/rooms/me/layout`, `POST /api/v1/houses/{houseId}/missions/{missionId}/contribute` |
| 사진으로 가구를 만들고 제작자의 가구 구매하기 | `POST /api/v1/me/furniture-generations`, `POST /api/v1/market/shop/{id}/purchase` |
| 집 채팅방에 메시지 보내기 | `POST /api/v1/chat/rooms/{roomId}/messages` |

[사용자 API 전체 목록 (11월 7일 기준)](docs/readme/user-api.md) · [API 계약](https://github.com/TripleS-soma/rougether-spec/blob/main/api.md) · [관리자 기능](admin-api/src/main/java/com/triples/rougether/adminapi)

## 인증과 권한

모바일 요청은 소셜 로그인으로 받은 JWT에서 회원을 식별한 뒤 투두 소유권이나 집 멤버십을 검사하고, 관리자 웹은 별도 계정과 세션으로 인증한다.

갱신 응답을 놓친 기기는 회전 직후의 유예 시간 안에 다시 받을 수 있고, 그 이후 옛 토큰이 재사용되면 해당 기기의 토큰 계열을 폐기한다. [갱신과 재사용 판정](user-api/src/main/java/com/triples/rougether/userapi/auth/service/RefreshTokenRotator.java)

## 데이터 모델

루틴은 반복 계획과 날짜별 수행 기록을, 지갑은 현재 잔액과 지급 원장을, 집 미션은 목표와 구성원별 일일 기여를 나눠 저장한다. [전체 ERD](https://github.com/TripleS-soma/rougether-spec/blob/main/erd.md)

## 투두 완료와 보상은 어떻게 같이 반영되나

루틴과 투두는 하루 기본 보상 한도 100코인을 공유하므로 두 완료 경로 모두 회원과 지갑을 같은 순서로 잠근다.

![오늘 기본 보상 90코인을 받은 회원이 당일 투두를 완료하면 10코인과 방 성장이 함께 반영되고, 같은 투두를 다시 완료해도 추가 보상은 없다.](docs/readme/figures/todo-reward.svg)

지갑 처리에 실패하면 완료 표시까지 함께 되돌린다. [롤백 통합 테스트](user-api/src/test/java/com/triples/rougether/userapi/todo/service/TodoCompletionRollbackTest.java)

## 도메인별 처리 흐름

### 사진으로 가구 만들기

사진을 접수할 때 생성권을 예약하고, SQS가 같은 메시지를 다시 보내도 가구 지급과 생성권 차감은 각각 한 번만 반영한다.

![사진 업로드 후 대기 상태와 발행 이벤트를 함께 기록하고, Lambda가 실행권을 확인한 뒤 성공하면 지급하고 실패하거나 만료되면 예약을 반환한다.](docs/readme/figures/furniture.svg)

[생성권 구매 및 스토어 알림](docs/work/furniture-credit-payments.md) · [커밋 응답 유실과 중복 전달 테스트](user-api/src/test/java/com/triples/rougether/userapi/furniture/FurnitureLambdaIntegrationTest.java)

| 기능 | 동작 |
|---|---|
| [오늘 화면과 캘린더](docs/work/agenda-read-model.md) | 같은 날짜의 루틴과 투두를 한곳에서 조립해 두 화면에 내려준다. |
| [집 미션](docs/work/house-mission-query.md) | 여섯 명 중 두 명이 기여하면 ‘두 명 참여’는 달성이고 ‘절반 참여’는 한 명이 더 필요하다. |
| [집 채팅](docs/work/house-chat.md) | HTTP로 저장한 메시지를 커밋 후 WebSocket으로 알리고, 재접속한 앱은 마지막 순서 뒤부터 읽는다. |
| [가구 거래소](https://github.com/TripleS-soma/rougether-server/pull/488) | 제작자가 정한 가격에 즉시 구매하며, 고정가 모드에서는 옛 지정가 주문의 신규 접수와 수정을 막는다. |
| [관리자 활동 통계](docs/operations/admin-user-activity.md) | 어제 만든 할 일을 오늘 끝내면 생성과 완료가 각 날짜에 따로 집계된다. |

## 로컬에서 실행하기

JDK 25와 Docker를 준비하고, MySQL이 연결을 받을 수 있을 때 사용자 API를 시작한다.

```bash
docker compose up -d mysql
docker compose logs --tail=30 mysql
./gradlew :user-api:bootRun
```

[로컬 헬스 확인](http://localhost:8080/api/v1/health) · [Swagger UI](http://localhost:8080/swagger-ui/index.html) · [관리자, 배치, Docker 실행 방법](docs/readme/local-development.md)

## 테스트와 CI

Docker를 켜고 `./gradlew test`를 실행하면 MySQL 통합 테스트에서 투두 완료의 롤백과 집 미션의 동시 보상 수령을 확인할 수 있다.

[집 미션 동시성 테스트](user-api/src/test/java/com/triples/rougether/userapi/house/HouseMissionDailyConcurrencyTest.java) · [PR 검증 워크플로](.github/workflows/pr-gate.yml) · [로컬 스모크 테스트](qa/k6/README.md)

## 배포와 모니터링

| 환경 | 요청 또는 배포 경로 |
|---|---|
| 서울 운영 | Lightsail에서 API, 배치, MySQL 실행 / S3에 사진 저장 / SQS와 Lambda로 가구 생성 |
| [개발 배포](deploy/terraform/ec2/README.md) | GitHub Actions가 EC2의 비활성 API 슬롯을 기동하고 헬스 확인 후 nginx가 요청을 전환 |
| [격리 부하 실험](docs/performance/mentor-review.md) | k6 → ALB → ECS Fargate → RDS MySQL |

### 2026년 11월 29일 운영 환경 이전

기존 DB와 사진 업로드의 쓰기를 동결하고 테이블 116개의 행 수와 S3 객체 911개의 해시를 대조한 뒤, 기존 앱 주소와 새 주소가 같은 서울 API에 닿도록 전환했다.

기존 앱 주소에서는 06:31~07:23에 매분 5xx가 관측됐고, 복구 후 07:24부터 정오 전까지 같은 경로의 9,350건에서는 5xx가 없었다. [이전 타임라인과 기동 장애 원인](docs/operations/2026-11-29-aws-cutover.md)

## 성능과 장애 복구

### 1,500 RPS에서 느려진 두 초

격리 실험에서 API 한 대에 초당 1,500건을 보냈을 때 응답이 밀린 두 초 동안 DB 연결 40개가 모두 사용 중이었고 스레드 160개가 연결을 기다렸다.

![14시 33분 19~22초의 HTTP p95는 156, 461, 349, 41ms였으며 DB 연결 대기 스레드는 각각 0, 160, 160, 0개였다.](docs/readme/figures/pool-wait.svg)

다음 초에는 DB CPU가 여전히 95%를 넘었지만 대기는 사라져 최초 지연을 일으킨 SQL까지는 특정하지 못했다. [초별 관측값과 해석](docs/performance/connection-spike.md)

| 검증 조건 | 결과 |
|---|---|
| [1,000 RPS를 API 네 대에 분산](docs/performance/mentor-review.md) | 서버별 수신 건수는 75,001 / 75,000 / 75,000 / 75,000건 |
| [60 RPS에서 API 두 대 중 한 대 중단](qa/scale/reports/2026-11-08-api-task-loss.md) | 정상 서버가 한 대였던 58.89초 동안 요청 3,533건에서 전송 실패와 5xx 0건 |
| [로컬 MySQL, 완료 기록 약 15만 건으로 리텐션 집계 비교](docs/operations/admin-memory-optimization-20261114.md) | 회원별 활동일을 SQL에서 집계해 35일 조회 시간을 1.09초에서 0.26초로 단축 |
| [격리 환경에서 배치 중단](docs/performance/batch-health-comparison.md) | 배치 헬스를 30초마다 확인해 Webex 장애 알림 도달 시간을 8분 8초에서 1분 37초로 단축 |

## 트러블슈팅과 변경 이력

- **부하 발생기 포화** — 진단용 HTTP 클라이언트와 수집 스레드를 재사용하자 1,000 RPS 실험에서 보내지 못한 요청이 60,027건에서 0건으로 줄었다. [실험 기록](https://github.com/TripleS-soma/rougether-server/issues/498)
- **통과하지만 50초 느린 테스트** — 활동 기록기가 다른 트랜잭션의 미커밋 회원을 기다리는 것을 확인하고, 인증 테스트에서 기록기를 분리했다. [CI 분석](docs/work/ci-backend-optimization-20261017.md)
- **멈춘 연속 기록** — 방에 방문한 날을 기준으로 현재 연속 일수를 다시 계산해 끊긴 기록이 계속 표시되는 문제를 고쳤다. [재현 조건](docs/troubleshooting/stale-streak-display.md)

[설계 기록](docs/architecture/README.md) · [트러블슈팅 목록](docs/troubleshooting/README.md) · [기여 가이드](CONTRIBUTING.md)
