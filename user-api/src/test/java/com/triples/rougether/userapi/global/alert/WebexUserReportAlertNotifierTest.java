package com.triples.rougether.userapi.global.alert;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatCode;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

// 건의사항·버그 제보 Webex 알림 - 본문 구성, 사용자 입력 무력화, 미설정·폭주 시 미전송.
class WebexUserReportAlertNotifierTest {

    private static final Instant NOW = Instant.parse("2026-12-14T11:00:00Z");

    private final ObjectMapper objectMapper = new ObjectMapper();
    private final MutableClock clock = new MutableClock(NOW);
    private HttpClient httpClient;

    @BeforeEach
    @SuppressWarnings("unchecked")
    void setUp() {
        httpClient = mock(HttpClient.class);
        HttpResponse<Void> response = mock(HttpResponse.class);
        when(response.statusCode()).thenReturn(200);
        when(httpClient.sendAsync(any(HttpRequest.class), any(HttpResponse.BodyHandler.class)))
                .thenReturn(CompletableFuture.completedFuture(response));
    }

    private WebexUserReportAlertNotifier notifier(String botToken, String roomId, int maxPerWindow) {
        return new WebexUserReportAlertNotifier(objectMapper, httpClient, botToken, roomId, "dev",
                maxPerWindow, Duration.ofMinutes(10), clock);
    }

    private String markdownOf(WebexUserReportAlertNotifier notifier, UserReportSubmitted event) {
        JsonNode payload = objectMapper.readTree(notifier.buildPayload(event, NOW));
        assertThat(payload.get("roomId").asString()).isEqualTo("test-room-id");
        return payload.get("markdown").asString();
    }

    @Test
    void 건의사항은_종류와_번호_제목_내용_작성자를_담는다() {
        String markdown = markdownOf(notifier("test-bot-token", "test-room-id", 20),
                UserReportSubmitted.suggestion(12L, 34L, "다크 모드", "밤에 눈이 부셔요"));

        assertThat(markdown)
                .startsWith("**[DEV] 건의사항 #12**")
                .contains("제목: `다크 모드`")
                .contains("밤에 눈이 부셔요")
                .contains("작성자: userId `34`")
                .contains("2026-12-14T11:00:00Z")
                .doesNotContain("앱 버전")
                .doesNotContain("test-bot-token");
    }

    @Test
    void 버그_제보는_앱_버전과_기기_스크린샷_수를_함께_담는다() {
        String markdown = markdownOf(notifier("test-bot-token", "test-room-id", 20),
                UserReportSubmitted.bugReport(7L, 34L, "완료 버튼 안 눌림", "오늘 탭에서 안 됩니다",
                        "1.5.6", "iPhone 15 / iOS 18", 2));

        assertThat(markdown)
                .startsWith("**[DEV] 버그 제보 #7**")
                .contains("앱 버전: `1.5.6`")
                .contains("기기: `iPhone 15 / iOS 18`")
                .contains("스크린샷: 2장");
    }

    @Test
    void 버그_제보의_빈_메타는_하이픈으로_표시한다() {
        String markdown = markdownOf(notifier("test-bot-token", "test-room-id", 20),
                UserReportSubmitted.bugReport(7L, 34L, "제목", "내용", null, null, 0));

        assertThat(markdown)
                .contains("앱 버전: `-`")
                .contains("기기: `-`")
                .contains("스크린샷: 0장");
    }

    @Test
    void 사용자_입력의_멘션과_코드_표시를_무력화한다() {
        String markdown = markdownOf(notifier("test-bot-token", "test-room-id", 20),
                UserReportSubmitted.suggestion(1L, 2L, "`제목` <@all>",
                        "첫 줄\n```\n**굵게** [링크](https://example.com) @all"));

        assertThat(markdown)
                .doesNotContain("@all")
                .contains("＠all")
                .contains("제목: `'제목' <＠all>`");
        // 내용은 코드 블록 하나에만 들어가야 한다: 블록을 여닫는 표시 두 개 외에 백틱이 없어야 함.
        String withoutFence = markdown.replace("```", "");
        assertThat(markdown.length() - withoutFence.length()).isEqualTo(6);
        assertThat(withoutFence.replace("`'제목' <＠all>`", "").replace("userId `2`", ""))
                .doesNotContain("`");
    }

    @Test
    void 내용의_줄바꿈은_유지하고_긴_내용은_자른다() {
        String longContent = "첫 줄\r\n둘째 줄\n" + "가".repeat(2000);

        String markdown = markdownOf(notifier("test-bot-token", "test-room-id", 20),
                UserReportSubmitted.suggestion(1L, 2L, "제목", longContent));

        assertThat(markdown).contains("첫 줄\n둘째 줄\n").contains("…").doesNotContain("\r");
        assertThat(markdown.length()).isLessThan(1400);
    }

    @Test
    void 이모지_중간에서_자르지_않는다() {
        String markdown = markdownOf(notifier("test-bot-token", "test-room-id", 20),
                UserReportSubmitted.suggestion(1L, 2L, "제목", "가".repeat(998) + "😀😀"));

        assertThat(markdown).contains("가".repeat(998) + "…");
        assertThat(markdown.chars().filter(c -> Character.isSurrogate((char) c)).count()).isZero();
    }

    @Test
    void 설정된_방으로_봇_토큰을_실어_한_번_보낸다() {
        notifier("test-bot-token", "test-room-id", 20)
                .onSubmitted(UserReportSubmitted.suggestion(12L, 34L, "제목", "내용"));

        ArgumentCaptor<HttpRequest> request = ArgumentCaptor.forClass(HttpRequest.class);
        verify(httpClient, times(1)).sendAsync(request.capture(), any());
        assertThat(request.getValue().uri().toString()).isEqualTo("https://webexapis.com/v1/messages");
        assertThat(request.getValue().method()).isEqualTo("POST");
        assertThat(request.getValue().headers().firstValue("Authorization"))
                .contains("Bearer test-bot-token");
    }

    @Test
    void 봇_토큰이나_방이_없으면_보내지_않는다() {
        notifier(" ", "test-room-id", 20).onSubmitted(UserReportSubmitted.suggestion(1L, 2L, "제목", "내용"));
        notifier("test-bot-token", null, 20).onSubmitted(UserReportSubmitted.suggestion(1L, 2L, "제목", "내용"));

        verify(httpClient, never()).sendAsync(any(), any());
    }

    @Test
    void 구간_안에서_한도를_넘는_제보는_보내지_않고_구간이_지나면_다시_보낸다() {
        WebexUserReportAlertNotifier notifier = notifier("test-bot-token", "test-room-id", 2);

        notifier.onSubmitted(UserReportSubmitted.suggestion(1L, 2L, "제목", "내용"));
        notifier.onSubmitted(UserReportSubmitted.bugReport(2L, 2L, "제목", "내용", null, null, 0));
        clock.advance(Duration.ofMinutes(9));
        notifier.onSubmitted(UserReportSubmitted.suggestion(3L, 2L, "제목", "내용"));
        verify(httpClient, times(2)).sendAsync(any(), any());

        clock.advance(Duration.ofMinutes(1));
        notifier.onSubmitted(UserReportSubmitted.suggestion(4L, 2L, "제목", "내용"));
        verify(httpClient, times(3)).sendAsync(any(), any());
    }

    @Test
    void 전송이_실패해도_예외를_밖으로_내지_않는다() {
        when(httpClient.sendAsync(any(), any())).thenThrow(new IllegalStateException("closed"));

        assertThatCode(() -> notifier("test-bot-token", "test-room-id", 20)
                .onSubmitted(UserReportSubmitted.suggestion(1L, 2L, "제목", "내용")))
                .doesNotThrowAnyException();
    }

    private static final class MutableClock extends Clock {
        private final AtomicReference<Instant> now;

        private MutableClock(Instant start) {
            this.now = new AtomicReference<>(start);
        }

        private void advance(Duration duration) {
            now.updateAndGet(current -> current.plus(duration));
        }

        @Override
        public ZoneId getZone() {
            return ZoneOffset.UTC;
        }

        @Override
        public Clock withZone(ZoneId zone) {
            return this;
        }

        @Override
        public Instant instant() {
            return now.get();
        }
    }
}
