package com.triples.rougether.userapi.global.alert;

// 사용자가 건의사항·버그 제보를 제출했을 때 내는 이벤트. 운영 알림(WebexUserReportAlertNotifier)이 커밋 뒤에 받는다.
// 작성자는 내부 userId 만 싣는다 - 닉네임·이메일은 외부 메신저로 내보내지 않음.
public record UserReportSubmitted(Kind kind, Long reportId, Long userId, String title, String content,
                                  String appVersion, String deviceInfo, int screenshotCount) {

    public enum Kind {
        SUGGESTION("건의사항"),
        BUG_REPORT("버그 제보");

        private final String label;

        Kind(String label) {
            this.label = label;
        }

        public String label() {
            return label;
        }
    }

    public static UserReportSubmitted suggestion(Long reportId, Long userId, String title, String content) {
        return new UserReportSubmitted(Kind.SUGGESTION, reportId, userId, title, content, null, null, 0);
    }

    public static UserReportSubmitted bugReport(Long reportId, Long userId, String title, String content,
                                                String appVersion, String deviceInfo, int screenshotCount) {
        return new UserReportSubmitted(Kind.BUG_REPORT, reportId, userId, title, content,
                appVersion, deviceInfo, screenshotCount);
    }
}
