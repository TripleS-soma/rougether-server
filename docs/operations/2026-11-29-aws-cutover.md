# 2026년 11월 29일 운영 환경 이전

AWS Innovation Sandbox 이용 종료에 대비해 서울 리전의 별도 AWS 계정으로 서비스를 옮겼다. 새 환경에서는 Lightsail에서 사용자 API, 관리자 API, 배치와 MySQL을 실행하고, 사진과 에셋은 S3에, 가구 생성 작업은 SQS와 Lambda에 둔다. 앱 업데이트를 아직 받지 못한 사용자도 같은 데이터를 보도록 **기존 앱 주소가 새 API로 요청을 전달하게 한 뒤** 모바일 업데이트를 발행했다.

| 시각 (KST) | 전환 과정과 사용자 영향 |
|---|---|
| 05:28 | 격리 환경에서 기존 주소와 새 주소를 통해 각각 저장한 테스트 데이터를 상대 경로에서 다시 읽었다. |
| 06:18~06:31 | 새 AI 가구 요청부터 닫았다. 진행 중인 작업과 미정산 예약이 0건인지 확인한 뒤 기존 작업 소비자를 멈췄다. |
| 06:31~07:23 | 기존 API를 점검 상태로 전환했다. 기존 업로드 링크와 DB의 쓰기까지 차단한 뒤 최종 데이터를 복원했다. 이 구간에는 기존 앱에서 루틴을 조회하거나 저장하는 요청도 실패할 수 있었다. |
| 07:23~07:24 | 기존 앱 주소와 새 주소 모두 서울의 사용자 API에 도달했다. 두 경로에서 헬스 요청은 200, 로그인 없이 보낸 회원 정보 요청은 401을 반환했다. 사용자 API, 관리자 API와 배치의 헬스도 각각 200이었다. |
| 07:30~07:38 | iOS 1.5.7, iOS 1.5.6, Android 1.5.6 순으로 운영 OTA를 발행했다. 각 런타임에서 실제 배포 번들을 내려받아 체크섬, 새 API와 에셋 CDN 주소를 확인했다. 업데이트를 적용한 앱은 Sandbox를 거치지 않는다. |

**데이터를 다시 열기 전에 확인한 것.** AWS 밖에 보관한 암호화 백업으로 MySQL을 복원했다. 원본과 테이블 116개의 행 수(총 740,489행)와 Flyway 이력이 일치했고, 검사한 외래 키에서 부모 행이 없는 참조는 0건이었다. S3 객체 911개의 SHA-256과 메타데이터를 대조했고, 원본에서 삭제된 5개 키는 대상에서도 조회되지 않았다. 채팅, 피드, 버그 제보와 가구 원본의 비공개 표본은 익명 요청에 403을 반환했다. [DB 복원 기록](https://github.com/TripleS-soma/rougether-server/actions/runs/46194036272)

**점검이 길어진 이유.** 새 서버의 API 프로세스가 실행 JAR을 읽지 못해 첫 기동에 실패했다. 읽기 권한을 고친 뒤에는 게이트웨이가 배치용 고정 IP를 먼저 할당받아 배치를 기동할 때 주소가 충돌했다. 이미 복원한 DB와 변경 기록(binlog)을 유지한 채 충돌을 해결하고 서비스를 열었다. 다음 전환의 리허설에는 실제 서비스 계정으로 JAR을 여는 검사와, 기동부터 쓰기 활성화까지 동일한 네트워크 구성을 쓰는 검사가 필요하다. [JAR 권한 수정](https://github.com/TripleS-soma/rougether-server/commit/9d938f537458dd9299d01727788c55cad78321c2) · [네트워크 복구](https://github.com/TripleS-soma/rougether-server/commit/eae183013ad60e62d2befb0d0902df8fe7028f5a) · [서비스 활성화](https://github.com/TripleS-soma/rougether-server/actions/runs/46196103130)

**오전 사용자 영향.** 기존 앱의 CloudFront 경로에서 06:31부터 07:23까지 매분 5xx가 관측됐다. 복구 후 07:24부터 정오 전까지 같은 경로의 요청 9,350건에서 5xx는 0건이었다. 이 집계에는 OTA 적용 후 새 API로 직접 보낸 요청이 포함되지 않는다. 12:12 점검에서 사용자 API, 관리자 API, 배치가 모두 200을 반환했고 직전 1시간의 세 컨테이너 로그에서 ERROR와 FATAL은 0건이었다. 개별 사용자의 로그인과 루틴 저장 성공률은 별도 확인이 필요하다. [정오 서비스 점검](https://github.com/TripleS-soma/rougether-server/actions/runs/46219156488) [복구 직후 서비스 점검](https://github.com/TripleS-soma/rougether-server/actions/runs/46196404661) · [iOS 1.5.7 OTA](https://github.com/TripleS-soma/rougether-mobile/actions/runs/46196770880) · [iOS 1.5.6 OTA](https://github.com/TripleS-soma/rougether-mobile/actions/runs/46197130927) · [Android 1.5.6 OTA](https://github.com/TripleS-soma/rougether-mobile/actions/runs/46197354245)
