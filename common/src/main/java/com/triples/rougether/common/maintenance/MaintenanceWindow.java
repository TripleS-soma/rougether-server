package com.triples.rougether.common.maintenance;

import java.time.Duration;

// 공개 CDN 문서. 시각은 모두 epoch milliseconds. 종료 시각은 배타적이다.
public record MaintenanceWindow(long announceAt, long startAt, long endAt, String message) {
    public static final String KEY = "items/_system/maintenance.json";
    public static final MaintenanceWindow OFF = new MaintenanceWindow(0, 0, 0, "");

    public MaintenanceWindow {
        if (message == null || message.length() > 240 || announceAt < 0 || announceAt > startAt
                || (endAt == 0 ? startAt != 0 || !message.isEmpty()
                : startAt <= 0 || endAt <= startAt || endAt - startAt > Duration.ofDays(1).toMillis()
                        || message.isBlank())) {
            throw new IllegalArgumentException("점검 시각과 안내 문구를 확인해 주세요. 점검은 최대 24시간입니다.");
        }
    }

    public boolean active(long now) {
        return startAt <= now && now < endAt;
    }
}
