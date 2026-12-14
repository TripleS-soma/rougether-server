package com.triples.rougether.userapi.global.alert;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.format.DateTimeFormatter;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.transaction.event.TransactionPhase;
import org.springframework.transaction.event.TransactionalEventListener;
import tools.jackson.databind.ObjectMapper;

// 건의사항·버그 제보가 들어오면 운영 알림과 같은 Webex 방으로 알린다.
// - 저장이 커밋된 뒤에만 보낸다(롤백된 제보로 알림이 가지 않게).
// - 전송은 비동기이고 실패해도 제출 응답에 영향을 주지 않는다.
// - 제목·내용은 사용자 입력이라 멘션·마크다운이 동작하지 않게 코드 표시 안에 넣는다.
// - 공개 API 로 방을 도배하거나 봇이 Webex 호출 제한에 걸려 오류 알림까지 막히지 않도록,
//   구간당 전송 수에 상한을 둔다. 넘친 제보는 알림만 빠지고 저장·관리자 화면에는 그대로 남는다.
@Component
public class WebexUserReportAlertNotifier {

    private static final Logger log = LoggerFactory.getLogger(WebexUserReportAlertNotifier.class);
    private static final URI MESSAGES_URI = URI.create("https://webexapis.com/v1/messages");
    private static final Duration REQUEST_TIMEOUT = Duration.ofSeconds(5);
    private static final int MAX_TITLE_LENGTH = 100;
    private static final int MAX_META_LENGTH = 100;
    // Webex 메시지 한도(7,439바이트) 안에 들도록 한글 기준 약 3KB 에서 자른다. 전문은 관리자 화면에서 본다.
    private static final int MAX_CONTENT_LENGTH = 1000;

    private final ObjectMapper objectMapper;
    private final HttpClient httpClient;
    private final String botToken;
    private final String roomId;
    private final String environment;
    private final int maxPerWindow;
    private final Duration window;
    private final Clock clock;
    private final AtomicReference<SendWindow> sendWindow = new AtomicReference<>();

    @Autowired
    public WebexUserReportAlertNotifier(
            ObjectMapper objectMapper,
            @Value("${operations.webex.bot-token:}") String botToken,
            @Value("${operations.webex.room-id:}") String roomId,
            @Value("${operations.webex.environment:dev}") String environment,
            @Value("${operations.webex.user-report-max-per-window:20}") int maxPerWindow,
            @Value("${operations.webex.user-report-window:PT10M}") Duration window) {
        this(objectMapper,
                HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3)).build(),
                botToken, roomId, environment, maxPerWindow, window, Clock.systemUTC());
    }

    WebexUserReportAlertNotifier(ObjectMapper objectMapper, HttpClient httpClient, String botToken,
                                 String roomId, String environment, int maxPerWindow, Duration window,
                                 Clock clock) {
        this.objectMapper = objectMapper;
        this.httpClient = httpClient;
        this.botToken = botToken == null ? "" : botToken.strip();
        this.roomId = roomId == null ? "" : roomId.strip();
        this.environment = inline(environment, 30).toUpperCase(Locale.ROOT);
        this.maxPerWindow = Math.max(maxPerWindow, 0);
        this.window = window.isNegative() ? Duration.ZERO : window;
        this.clock = clock;
    }

    @TransactionalEventListener(phase = TransactionPhase.AFTER_COMMIT)
    public void onSubmitted(UserReportSubmitted event) {
        try {
            send(event);
        } catch (RuntimeException exception) {
            log.warn("Webex user report alert dispatch failed: kind={} reportId={} cause={}",
                    event.kind(), event.reportId(), exception.getClass().getSimpleName());
        }
    }

    private void send(UserReportSubmitted event) {
        if (botToken.isBlank() || roomId.isBlank()) {
            return;
        }
        Instant now = clock.instant();
        if (!acquirePermit(now)) {
            log.warn("Webex user report alert suppressed by rate limit: kind={} reportId={}",
                    event.kind(), event.reportId());
            return;
        }

        HttpRequest request = HttpRequest.newBuilder(MESSAGES_URI)
                .timeout(REQUEST_TIMEOUT)
                .header("Authorization", "Bearer " + botToken)
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(buildPayload(event, now)))
                .build();

        httpClient.sendAsync(request, HttpResponse.BodyHandlers.discarding())
                .orTimeout(REQUEST_TIMEOUT.toSeconds() + 1, TimeUnit.SECONDS)
                .whenComplete((response, failure) -> {
                    if (failure != null) {
                        log.warn("Webex user report alert delivery failed: kind={} reportId={} cause={}",
                                event.kind(), event.reportId(), failure.getClass().getSimpleName());
                    } else if (response.statusCode() < 200 || response.statusCode() >= 300) {
                        log.warn("Webex user report alert returned status={}: kind={} reportId={}",
                                response.statusCode(), event.kind(), event.reportId());
                    } else {
                        log.info("Webex user report alert delivered: kind={} reportId={}",
                                event.kind(), event.reportId());
                    }
                });
    }

    // 고정 구간 카운터. 구간이 지났으면 새 구간을 열고, 아니면 한도 안에서만 수를 올린다.
    private boolean acquirePermit(Instant now) {
        while (true) {
            SendWindow current = sendWindow.get();
            SendWindow next = current == null || !now.isBefore(current.startedAt().plus(window))
                    ? new SendWindow(now, 1)
                    : new SendWindow(current.startedAt(), current.count() + 1);
            if (next.count() > maxPerWindow) {
                return false;
            }
            if (sendWindow.compareAndSet(current, next)) {
                return true;
            }
        }
    }

    String buildPayload(UserReportSubmitted event, Instant occurredAt) {
        StringBuilder markdown = new StringBuilder()
                .append("**[%s] %s #%d**\n\n".formatted(environment, event.kind().label(), event.reportId()))
                .append("제목: `%s`  \n".formatted(inline(event.title(), MAX_TITLE_LENGTH)))
                .append("작성자: userId `%d`  \n".formatted(event.userId()));
        if (event.kind() == UserReportSubmitted.Kind.BUG_REPORT) {
            markdown.append("앱 버전: `%s`  \n".formatted(inline(event.appVersion(), MAX_META_LENGTH)))
                    .append("기기: `%s`  \n".formatted(inline(event.deviceInfo(), MAX_META_LENGTH)))
                    .append("스크린샷: %d장  \n".formatted(event.screenshotCount()));
        }
        markdown.append("시각: %s\n\n".formatted(DateTimeFormatter.ISO_INSTANT.format(occurredAt)))
                .append("```\n%s\n```".formatted(block(event.content(), MAX_CONTENT_LENGTH)));

        return objectMapper.writeValueAsString(Map.of(
                "roomId", roomId,
                "markdown", markdown.toString()));
    }

    // 한 줄 코드 표시(`...`) 안에 넣을 값: 줄바꿈을 없애고, 코드 표시를 닫는 백틱과 멘션을 무력화한다.
    private static String inline(String value, int maxLength) {
        if (value == null || value.isBlank()) {
            return "-";
        }
        return truncate(neutralize(value).replace('\n', ' ').strip(), maxLength);
    }

    // 코드 블록 안에 넣을 값: 줄바꿈은 살리되 빈 줄이 길게 이어지지 않게 줄인다.
    private static String block(String value, int maxLength) {
        if (value == null || value.isBlank()) {
            return "-";
        }
        return truncate(neutralize(value).replaceAll("\n{3,}", "\n\n").strip(), maxLength);
    }

    private static String neutralize(String value) {
        return value
                .replace("\r\n", "\n")
                .replace('\r', '\n')
                .replace('`', '\'')
                .replace('@', '＠');
    }

    private static String truncate(String value, int maxLength) {
        if (value.length() <= maxLength) {
            return value;
        }
        // 이모지 같은 서로게이트 쌍의 앞쪽 절반만 남으면 깨진 글자로 나가므로 한 칸 앞에서 자른다.
        int end = maxLength - 1;
        if (Character.isHighSurrogate(value.charAt(end - 1))) {
            end--;
        }
        return value.substring(0, end) + "…";
    }

    private record SendWindow(Instant startedAt, int count) {
    }
}
