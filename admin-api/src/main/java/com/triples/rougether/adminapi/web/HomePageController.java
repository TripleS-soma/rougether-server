package com.triples.rougether.adminapi.web;

import com.triples.rougether.adminapi.user.service.AdminUserQueryService;
import java.security.Principal;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.dao.DataAccessException;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.GetMapping;

@Controller
@RequiredArgsConstructor
@Slf4j
public class HomePageController {
    private static final DateTimeFormatter KST = DateTimeFormatter.ofPattern("M월 d일 HH:mm")
            .withZone(ZoneId.of("Asia/Seoul"));
    private final AdminUserQueryService users;

    @GetMapping("/")
    public String home(Principal principal, Model model) {
        model.addAttribute("username", principal.getName());
        try {
            var metrics = users.getHomeMetrics();
            model.addAttribute("metrics", metrics);
            model.addAttribute("asOf", KST.format(metrics.asOf()));
        } catch (DataAccessException ex) {
            log.warn("Admin home metrics unavailable", ex);
        }
        return "home";
    }
}
