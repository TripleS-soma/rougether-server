# 개인 AWS 운영 API 배포

사용자 API와 관리자 API는 서울의 기존 Lightsail 서버에서 실행한다. 배포는 서버 저장소의 `docker-publish.yml`에서 처리한다.

1. `main` 푸시 또는 Actions의 **Production blue-green deploy → Run workflow**가 전체 검증 결과와 커밋의 소스 트리를 대조한다. 문서만 바뀐 푸시는 제외한다.
2. **개인 AWS 운영 API 블루그린 → Review deployments**에서 운영자가 커밋을 확인하고 한 번 승인한다. GitHub는 보호된 `personal-production` 환경에서 OIDC로 최대 한 시간 동안 배포 역할을 사용한다.
3. 승인 후 고정 CloudFormation 템플릿으로 서울에 4GB 임시 서버 한 대를 만든다. 검증된 두 JAR와 HTTPS 응답을 확인한 뒤 임시 서버로 트래픽을 보내고, 기존 서버에서 새 앱을 시작해 트래픽을 되돌린다.
4. 워크플로의 `production-proof` 산출물에는 실제 JAR 해시, 사용자·관리자 상태, 최근 한 시간 오류 수와 코인 원장 집계가 남는다. 결제 요청 수가 0이면 다음 실제 요청이 들어와야 차감 여부를 판단할 수 있다.
5. 기존 서버가 트래픽을 받는지 확인한 뒤 임시 DB 연결과 인증 정보를 제거하고 임시 스택과 SSM 등록을 삭제한다. 전환 실패 시 기존 버전으로 복귀한다. 어느 쪽이 응답하는지 증명할 수 없으면 접근 가능한 슬롯을 보전한다. 실패한 실행과 원래 호스트의 복구 결과를 먼저 확인한다.

DB 스키마 변경은 기존 JAR의 Flyway 이력과 비교해 차단한다. 이 경로는 사용자·관리자 API를 교체하며, 배치, 가구 Lambda, 모바일 OTA는 각각의 배포 절차를 사용한다.

## 최초 설치와 배포 엔진 변경

계정 `940482450790`의 운영자가 저장소 루트에서 `AWS_PROFILE=rougether-personal python3 deploy/personal-cd/bootstrap.py`를 실행한다. GitHub에서 `personal-production`의 승인자와 `main` 제한을 검증하고, 버전이 고정된 템플릿, 내용 해시로 식별하는 SSM 문서, 전용 역할을 등록한다. 일반 앱 배포에는 이 설치 절차가 필요하지 않다. 배포 엔진이나 인프라 정의를 바꿀 때는 해당 변경을 검토하고 등록한다.
