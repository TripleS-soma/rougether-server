package com.triples.rougether.adminapi.maintenance;

import com.triples.rougether.adminapi.asset.config.AssetProperties;
import com.triples.rougether.common.maintenance.MaintenanceWindow;
import java.security.Principal;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.servlet.mvc.support.RedirectAttributes;
import software.amazon.awssdk.core.sync.RequestBody;
import software.amazon.awssdk.services.s3.S3Client;
import software.amazon.awssdk.services.s3.model.PutObjectRequest;
import software.amazon.awssdk.services.s3.model.S3Exception;
import tools.jackson.databind.ObjectMapper;

@Controller
@RequiredArgsConstructor
@Slf4j
public class MaintenanceController {
    private static final ZoneId SEOUL = ZoneId.of("Asia/Seoul");
    private static final DateTimeFormatter FORMAT = DateTimeFormatter.ofPattern("uuuu-MM-dd'T'HH:mm").withZone(SEOUL);
    private final AssetProperties assets;
    private final S3Client s3;
    private final ObjectMapper mapper;

    @GetMapping("/maintenance")
    public String page(Model model, Principal principal) {
        model.addAttribute("username", principal.getName());
        model.addAttribute("publicUrl", assets.publicBaseUrl().strip().replaceFirst("/+$", "") + "/" + MaintenanceWindow.KEY);
        try {
            var object = s3.getObjectAsBytes(r -> r.bucket(assets.s3().bucket()).key(MaintenanceWindow.KEY));
            var window = mapper.readValue(object.asByteArray(), MaintenanceWindow.class);
            long now = System.currentTimeMillis();
            model.addAttribute("state", window.active(now) ? "점검 중" : window.endAt() <= now ? "정상 운영"
                    : now < window.announceAt() ? "공지 대기" : "사전 공지 중");
            if (window.endAt() > now) {
                model.addAttribute("announce", format(window.announceAt()));
                model.addAttribute("start", format(window.startAt()));
                model.addAttribute("end", format(window.endAt()));
                model.addAttribute("message", window.message());
                model.addAttribute("scheduled", true);
            }
            model.addAttribute("published", mapper.writeValueAsString(window));
            model.addAttribute("revision", object.response().eTag());
        } catch (S3Exception ex) {
            // ListBucket 권한이 없으면 없는 키에도 403이 온다. 최초 생성만 조건부 허용.
            if (ex.statusCode() == 404 || ex.statusCode() == 403) {
                model.addAttribute("initialize", true);
            } else {
                readError(model, ex);
            }
        } catch (RuntimeException ex) {
            readError(model, ex);
        }
        return "maintenance";
    }

    private void readError(Model model, RuntimeException ex) {
        log.warn("maintenance read failed: {}", ex.getClass().getSimpleName());
        model.addAttribute("error", "점검 정보를 읽지 못했습니다. 저장소 연결을 확인해 주세요.");
    }

    @PostMapping("/maintenance")
    public String publish(@RequestParam String revision, @RequestParam String action,
                          @RequestParam(defaultValue = "") String announce,
                          @RequestParam(defaultValue = "") String start,
                          @RequestParam(defaultValue = "") String end,
                          @RequestParam(defaultValue = "") String message,
                          Principal principal, RedirectAttributes flash) {
        try {
            var put = PutObjectRequest.builder().bucket(assets.s3().bucket()).key(MaintenanceWindow.KEY)
                    .contentType("application/json").cacheControl("public, max-age=0, s-maxage=10, must-revalidate");
            MaintenanceWindow window = MaintenanceWindow.OFF;
            if ("initialize".equals(action)) {
                put.ifNoneMatch("*");
            } else {
                if (!revision.matches("\"[a-fA-F0-9-]+\"")) {
                    throw new IllegalArgumentException("새로고침 후 다시 시도해 주세요.");
                }
                put.ifMatch(revision);
                if ("save".equals(action) || "now".equals(action)) {
                    long now = System.currentTimeMillis();
                    long from = "now".equals(action) ? now / 60000 * 60000 : parse(start);
                    long until = parse(end);
                    if (until <= now || ("save".equals(action) && from <= now && !matchesActiveStart(from, revision))) {
                        throw new IllegalArgumentException("미래 시각을 지정하거나 즉시 시작을 선택해 주세요.");
                    }
                    long notice = "now".equals(action) ? from : announce.isBlank() ? Math.min(from, now / 60000 * 60000) : parse(announce);
                    window = new MaintenanceWindow(notice, from, until, message.strip());
                } else if (!"cancel".equals(action)) {
                    throw new IllegalArgumentException("지원하지 않는 작업입니다.");
                }
            }
            s3.putObject(put.build(), RequestBody.fromBytes(mapper.writeValueAsBytes(window)));
            log.info("maintenance action={} admin={} start={} end={}", action, principal.getName(), window.startAt(), window.endAt());
            flash.addFlashAttribute("success", "점검 정보를 게시했습니다. 앱 반영까지 잠시 걸릴 수 있습니다.");
        } catch (DateTimeParseException ex) {
            flash.addFlashAttribute("error", "시작 및 종료 시각을 확인해 주세요.");
        } catch (IllegalArgumentException ex) {
            flash.addFlashAttribute("error", ex.getMessage());
        } catch (RuntimeException ex) {
            log.warn("maintenance publish failed: {}", ex.getClass().getSimpleName());
            boolean conflict = ex instanceof S3Exception s && (s.statusCode() == 412 || s.statusCode() == 409);
            flash.addFlashAttribute("error", conflict ? "이미 변경된 일정입니다. 최신 내용을 확인해 주세요."
                    : "게시 여부를 확인하지 못했습니다. 현재 일정과 저장소 권한을 확인해 주세요.");
        }
        return "redirect:/maintenance";
    }

    private boolean matchesActiveStart(long start, String revision) {
        var object = s3.getObjectAsBytes(r -> r.bucket(assets.s3().bucket()).key(MaintenanceWindow.KEY).ifMatch(revision));
        var current = mapper.readValue(object.asByteArray(), MaintenanceWindow.class);
        return current.startAt() == start && current.active(System.currentTimeMillis());
    }

    private static long parse(String value) {
        return LocalDateTime.parse(value).atZone(SEOUL).toInstant().toEpochMilli();
    }

    private static String format(long millis) {
        return FORMAT.format(Instant.ofEpochMilli(millis));
    }
}
