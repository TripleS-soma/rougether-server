# 모바일 사용자 API 목록

2026년 11월 7일 사용자 앱의 로컬 OpenAPI에서 추출한 139개 경로와 177개 HTTP 작업이며, 표에서는 공통 접두사 `/api/v1`을 생략했다.

[집계 시점의 소스](https://github.com/TripleS-soma/rougether-server/tree/a990f97e) · [요청과 응답 스키마](http://localhost:8080/swagger-ui/index.html)

<details>
<summary>로그인, 회원, 온보딩과 초대 (29개 작업)</summary>

| 기능 | 메서드와 경로 |
|---|---|
| 애플 로그인 | `POST /auth/apple` |
| 개발용 로그인 | `POST /auth/dev-login` |
| 구글 로그인 | `POST /auth/google` |
| 카카오 로그인 | `POST /auth/kakao` |
| 로그아웃 | `POST /auth/logout` |
| 토큰 재발급 | `POST /auth/refresh` |
| 내 정보 조회 | `GET /me` |
| 회원정보 수정 | `PUT /me` |
| 언어·개인 리마인드 시간대 수정 | `PATCH /me` |
| 회원탈퇴 | `DELETE /me` |
| 프로필 사진 등록·교체 | `PUT /me/profile-image` |
| 프로필 사진 삭제 | `DELETE /me/profile-image` |
| 캐릭터 마스터 목록 조회 | `GET /characters` |
| 목표 마스터 목록 조회 | `GET /goals` |
| 온보딩 상태 조회 | `GET /onboarding` |
| 대표 캐릭터 선택 (온보딩) | `PUT /onboarding/character` |
| 온보딩 목표 선택 저장 | `PUT /onboarding/goals` |
| 온보딩 집 선택 결과 조회 | `GET /onboarding/house` |
| 온보딩 집 선택 | `PUT /onboarding/house` |
| 초대코드 미리보기 | `GET /invites/by-code/{code}` |
| 내 초대코드 조회 | `GET /invites/me` |
| 초대코드 사용 | `POST /invites/redeem` |
| 내 보유 캐릭터 목록 조회 | `GET /me/characters` |
| 착용 캐릭터 교체 | `PUT /me/characters/select` |
| 캐릭터 악세사리 적용 | `PUT /me/characters/{userCharacterId}/accessories` |
| 캐릭터 악세사리 해제 | `DELETE /me/characters/{userCharacterId}/accessories/{characterSlotType}` |
| 실제 앱 foreground 활동 기록 | `POST /me/app-activity` |
| 내 앱 아이콘 상태 조회 | `GET /me/app-icon` |
| 사용자 API 상태 확인 | `GET /health` |

</details>

<details>
<summary>루틴, 투두, 일정과 회고 (32개 작업)</summary>

| 기능 | 메서드와 경로 |
|---|---|
| 내 카테고리 목록 조회 | `GET /categories` |
| 카테고리 생성 | `POST /categories` |
| 카테고리 수정 | `PUT /categories/{id}` |
| 카테고리 삭제 | `DELETE /categories/{id}` |
| 카테고리 집 연동 해제 | `DELETE /categories/{id}/house-link` |
| 내 루틴 목록 조회 | `GET /routines` |
| 루틴 등록 | `POST /routines` |
| 유사 루틴·투두 비교(캘린더 임포트 힌트) | `POST /routines/similarity` |
| 루틴 단건 조회 | `GET /routines/{id}` |
| 루틴 수정 | `PUT /routines/{id}` |
| 루틴 삭제 | `DELETE /routines/{id}` |
| 루틴 단체미션 연동 해제 | `DELETE /routines/{id}/house-mission-link` |
| 루틴 완료 체크 | `POST /routines/{id}/logs` |
| 루틴 완료 취소 | `DELETE /routines/{id}/logs` |
| 내 투두 목록 조회 | `GET /todos` |
| 투두 등록 | `POST /todos` |
| 투두 단건 조회 | `GET /todos/{id}` |
| 투두 수정 | `PUT /todos/{id}` |
| 투두 삭제 | `DELETE /todos/{id}` |
| 투두 완료 체크 | `POST /todos/{id}/complete` |
| 투두 완료 취소 | `DELETE /todos/{id}/complete` |
| 오늘 현황 조회 | `GET /today` |
| 캘린더 날짜별 루틴·투두 조회 | `GET /calendar` |
| 캘린더 월별 루틴·투두 전체·완료 개수 조회 | `GET /calendar/month` |
| 조정 추천 목록 조회 | `GET /recommendations` |
| 조정 추천 수락 | `POST /recommendations/{recommendationId}/accept` |
| 조정 추천 무시 | `POST /recommendations/{recommendationId}/dismiss` |
| 피드 댓글 신고 | `POST /feed/posts/{postId}/comments/{commentId}/reports` |
| 피드 게시물 신고 | `POST /feed/posts/{postId}/reports` |
| 거래소 종목(가구) 신고 | `POST /market/assets/{assetId}/reports` |
| 주간 회고 목록 조회 | `GET /reports/weekly` |
| 주간 회고 상세 조회 | `GET /reports/weekly/{reportId}` |

</details>

<details>
<summary>개인 방, 공동집, 집 미션과 구성원 (41개 작업)</summary>

| 기능 | 메서드와 경로 |
|---|---|
| 내 방 조회 | `GET /rooms/me` |
| 내 방 거미줄 청소 | `POST /rooms/me/cobweb/clean` |
| 내 방 자유배치 저장 | `PUT /rooms/me/layout` |
| 내 방 슬롯 배치 저장 | `PUT /rooms/me/slots` |
| 방명록 목록 조회 | `GET /rooms/{roomOwnerId}/guestbooks` |
| 방명록 작성 | `POST /rooms/{roomOwnerId}/guestbooks` |
| 집 탐색 목록 조회 | `GET /houses` |
| 공동집 생성 | `POST /houses` |
| 초대코드로 집 미리보기 | `GET /houses/by-code/{inviteCode}` |
| 집 커버 이미지 목록 조회 | `GET /houses/cover-images` |
| 초대코드로 집 참여 | `POST /houses/join-by-code` |
| 집 상세 조회 | `GET /houses/{houseId}` |
| 집 설정 수정 | `PUT /houses/{houseId}` |
| 온보딩 자동 입주 설정 조회 | `GET /houses/{houseId}/auto-join` |
| 온보딩 자동 입주 설정 변경 | `PUT /houses/{houseId}/auto-join` |
| 초대코드 재발급 | `POST /houses/{houseId}/invite-code` |
| 입주 신청 (구버전 호환 경로) | `POST /houses/{houseId}/join` |
| 대기 중인 입주 신청 목록 | `GET /houses/{houseId}/join-requests` |
| 입주 신청 | `POST /houses/{houseId}/join-requests` |
| 입주 신청 수락 | `POST /houses/{houseId}/join-requests/{requestId}/accept` |
| 입주 신청 거절 | `POST /houses/{houseId}/join-requests/{requestId}/reject` |
| 구성원 목록 조회 | `GET /houses/{houseId}/members` |
| 집 탈퇴 | `DELETE /houses/{houseId}/members/me` |
| 구성원 강퇴 | `DELETE /houses/{houseId}/members/{membershipId}` |
| 집 미리보기 (비구성원 가능) | `GET /houses/{houseId}/preview` |
| 소유권 양도 | `POST /houses/{houseId}/transfer-ownership` |
| 내 집 목록 조회 | `GET /me/houses` |
| 내 집 순서 변경 | `PUT /me/houses/order` |
| 내가 보낸 입주 신청 목록 조회 | `GET /me/join-requests` |
| 입주 신청 철회 | `DELETE /me/join-requests/{requestId}` |
| 단체 미션 목록 조회 | `GET /houses/{houseId}/missions` |
| 단체 미션 등록 | `POST /houses/{houseId}/missions` |
| 단체 미션 상세 조회 | `GET /houses/{houseId}/missions/{missionId}` |
| 단체 미션 삭제 | `DELETE /houses/{houseId}/missions/{missionId}` |
| 단체 미션 보상 받기 | `POST /houses/{houseId}/missions/{missionId}/claim` |
| 단체 미션 수행 체크 (기여) | `POST /houses/{houseId}/missions/{missionId}/contribute` |
| 집 멤버에게 응원 보내기 | `POST /houses/{houseId}/members/{membershipId}/cheer` |
| 집 멤버 그날 현황 조회 (루틴 + 투두, 완료 여부 포함) | `GET /houses/{houseId}/members/{membershipId}/day` |
| 집 멤버 방 조회 | `GET /houses/{houseId}/members/{membershipId}/room` |
| 집 멤버 방 거미줄 청소 | `POST /houses/{houseId}/members/{membershipId}/room/cobweb/clean` |
| 집 멤버 루틴 완료 내역 조회 | `GET /houses/{houseId}/members/{membershipId}/routine-completions` |

</details>

<details>
<summary>상점, 거래소, 재화와 가구 생성 (33개 작업)</summary>

| 기능 | 메서드와 경로 |
|---|---|
| 상점 아이템 목록 조회 | `GET /items` |
| 아이템 구매 | `POST /items/{itemId}/purchase` |
| 인벤토리 조회 | `GET /me/items` |
| 뽑기 머신 목록 조회 | `GET /gacha` |
| 뽑기 머신 상세 조회 | `GET /gacha/{id}` |
| 뽑기 실행 | `POST /gacha/{id}/draw` |
| 뽑기 보상 목록 조회 | `GET /gacha/{id}/rewards` |
| 내 재화 잔액 조회 | `GET /me/wallets` |
| 내 재화 증감 이력 조회 | `GET /me/wallets/histories` |
| 거래소 종목 목록 조회 | `GET /market/assets` |
| AI 가구 발행 | `POST /market/assets` |
| 거래소 종목 상세 조회 | `GET /market/assets/{assetId}` |
| 거래소 최근 체결 조회 | `GET /market/assets/{assetId}/trades` |
| 주문 접수 결과 조회 | `GET /market/commands/{commandId}` |
| 주문 접수 | `POST /market/orders` |
| 발행 재고 판매 주문 수량 수정 접수 | `POST /market/orders/{orderId}/amend` |
| 주문 취소 접수 | `POST /market/orders/{orderId}/cancel` |
| 내 판매 관리 가구 | `GET /me/market/assets` |
| 내 거래소 주문 목록 조회 | `GET /me/market/orders` |
| 고정가 상품 목록 | `GET /market/shop` |
| 내가 만든 가구 판매 등록 | `POST /market/shop` |
| 고정가 상품 상세 | `GET /market/shop/{id}` |
| 내 고정가 상품 수정 | `PUT /market/shop/{id}` |
| 표시 가격으로 즉시 구매 | `POST /market/shop/{id}/purchase` |
| 내 최근 가구 생성 작업 20개 | `GET /me/furniture-generations` |
| 가구 생성 작업 접수 | `POST /me/furniture-generations` |
| 가구 생성 상태 조회 | `GET /me/furniture-generations/{id}` |
| 완성 가구 재검토 | `POST /me/furniture-generations/{id}/feedback` |
| 가구 생성 이용권 잔액 | `GET /me/furniture-credits` |
| 가구 이용권 상품 목록 | `GET /me/furniture-credits/products` |
| 스토어 구매 검증 및 가구 이용권 지급 | `POST /me/furniture-credits/purchases` |
| Apple 결제 알림 수신 | `POST /billing/notifications/apple` |
| Google 결제 알림 수신 | `POST /billing/notifications/google` |

</details>

<details>
<summary>피드, 채팅, 차단과 알림 (33개 작업)</summary>

| 기능 | 메서드와 경로 |
|---|---|
| 피드 사진 한 장 업로드 | `POST /feed/images` |
| 피드 사진 조회 | `GET /feed/images/{imageId}` |
| 미사용 업로드 취소 | `DELETE /feed/images/{imageId}` |
| 전체 또는 작성자별 최신 피드 | `GET /feed/posts` |
| 게시물 등록 | `POST /feed/posts` |
| 게시물 상세 | `GET /feed/posts/{postId}` |
| 내 게시물 수정 | `PATCH /feed/posts/{postId}` |
| 내 게시물 삭제 | `DELETE /feed/posts/{postId}` |
| 댓글 목록 | `GET /feed/posts/{postId}/comments` |
| 댓글·대댓글 등록 | `POST /feed/posts/{postId}/comments` |
| 내 댓글 삭제 | `DELETE /feed/posts/{postId}/comments/{commentId}` |
| 대댓글 목록 | `GET /feed/posts/{postId}/comments/{commentId}/replies` |
| 좋아요 | `PUT /feed/posts/{postId}/like` |
| 좋아요 취소 | `DELETE /feed/posts/{postId}/like` |
| 채팅방 상세 조회 | `GET /chat/rooms/{roomId}` |
| 메시지 이력 조회 | `GET /chat/rooms/{roomId}/messages` |
| 메시지 보내기 | `POST /chat/rooms/{roomId}/messages` |
| 채팅 알림 설정 조회 | `GET /chat/rooms/{roomId}/notification` |
| 채팅 알림 설정 변경 | `PUT /chat/rooms/{roomId}/notification` |
| 읽음 위치 갱신 | `PUT /chat/rooms/{roomId}/read` |
| 집 채팅방 열기 | `POST /houses/{houseId}/chat-room` |
| 내가 차단한 사용자 목록 | `GET /me/blocks` |
| 사용자 차단 | `PUT /users/{userId}/block` |
| 사용자 차단 해제 | `DELETE /users/{userId}/block` |
| 알림 목록 조회 | `GET /notifications` |
| 알림 전체 삭제 | `DELETE /notifications` |
| 알림 전체 읽음 처리 | `PATCH /notifications/read-all` |
| 알림 개별 삭제 | `DELETE /notifications/{notificationId}` |
| 알림 읽음 처리 | `PATCH /notifications/{notificationId}/read` |
| 디바이스 토큰 등록 | `POST /users/me/device-tokens` |
| 디바이스 토큰 삭제 | `DELETE /users/me/device-tokens` |
| 알림 설정 조회 | `GET /users/me/notification-settings` |
| 알림 설정 변경 | `PATCH /users/me/notification-settings` |

</details>

<details>
<summary>출석, 미니게임과 버그 제보 (9개 작업)</summary>

| 기능 | 메서드와 경로 |
|---|---|
| 현재 연속 출석 이벤트 상태 조회 | `GET /events/attendance` |
| 오늘 출석 체크 | `POST /events/attendance/check-ins` |
| 이용 가능한 미니게임 목록 | `GET /minigames` |
| 게임별 전체 사용자 랭킹 | `GET /minigames/{gameCode}/leaderboard` |
| 게임 시작 | `POST /minigames/{gameCode}/runs` |
| 플레이 기록 제출 | `POST /minigames/{gameCode}/runs/{runId}/finish` |
| 버그 제보 제출 | `POST /bug-reports` |
| 내 버그 제보 목록 | `GET /me/bug-reports` |
| 내 버그 제보 스크린샷 조회 | `GET /me/bug-reports/screenshots` |

</details>
