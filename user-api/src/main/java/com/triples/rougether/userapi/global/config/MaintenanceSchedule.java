package com.triples.rougether.userapi.global.config;

import com.triples.rougether.common.maintenance.MaintenanceWindow;
import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import jakarta.servlet.Filter;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;

@Component
@ConditionalOnProperty(name = "asset.public-base-url")
@Slf4j
class MaintenanceSchedule {
    private final ScheduledExecutorService poller = Executors.newSingleThreadScheduledExecutor(
            Thread.ofPlatform().daemon().name("maintenance-poll").factory());
    private final HttpClient client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
    private final HttpRequest request;
    private final ObjectMapper mapper;
    private volatile MaintenanceWindow current = MaintenanceWindow.OFF;
    private boolean unavailable;

    MaintenanceSchedule(@Value("${asset.public-base-url}") String cdn, ObjectMapper mapper) {
        this.mapper = mapper;
        request = HttpRequest.newBuilder(URI.create(cdn.strip().replaceFirst("/+$", "") + "/" + MaintenanceWindow.KEY))
                .timeout(Duration.ofSeconds(3)).GET().build();
    }

    // 요청마다 외부 통신하지 않는다. 조회 실패 시에도 마지막 예약의 종료 시각을 지킨다.
    @PostConstruct
    void start() {
        refresh();
        poller.scheduleWithFixedDelay(this::refresh, 15, 15, TimeUnit.SECONDS);
    }

    @PreDestroy
    void close() {
        poller.shutdownNow();
        client.close();
    }

    private void refresh() {
        try {
            var response = client.send(request, HttpResponse.BodyHandlers.ofByteArray());
            if (response.statusCode() != 200) {
                failed("HTTP " + response.statusCode());
                return;
            }
            var next = mapper.readValue(response.body(), MaintenanceWindow.class);
            if (next == null) {
                failed("empty document");
                return;
            }
            current = next;
            unavailable = false;
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
        } catch (Exception ex) {
            failed(ex.getClass().getSimpleName());
        }
    }

    private void failed(String reason) {
        if (!unavailable) log.warn("maintenance schedule unavailable: {}", reason);
        unavailable = true;
    }

    Filter filter() {
        return (request, response, chain) -> {
            var http = (HttpServletRequest) request;
            String path = http.getRequestURI().substring(http.getContextPath().length());
            var window = current;
            if (!window.active(System.currentTimeMillis()) || !path.startsWith("/api/v1/")
                    || "OPTIONS".equals(http.getMethod()) || path.equals("/api/v1/health")
                    || path.equals("/api/v1/billing/notifications/apple")
                    || path.equals("/api/v1/billing/notifications/google")) {
                chain.doFilter(request, response);
                return;
            }
            var out = (HttpServletResponse) response;
            out.setStatus(503);
            out.setHeader("Cache-Control", "no-store");
            out.setHeader("Retry-After", "15");
            out.setContentType("application/json;charset=UTF-8");
            out.getOutputStream().write(mapper.writeValueAsBytes(java.util.Map.of(
                    "code", "SERVICE_MAINTENANCE", "message", window.message(), "endAt", window.endAt())));
        };
    }
}
