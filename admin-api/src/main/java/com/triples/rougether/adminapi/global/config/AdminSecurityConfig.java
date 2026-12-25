package com.triples.rougether.adminapi.global.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.authentication.UsernamePasswordAuthenticationFilter;

// 어드민 인증: admin_users 기반(AdminUserDetailsService) + BCrypt + Thymeleaf form login.
// 유저(소셜 로그인)와 완전히 분리. 로그인 후 메인(/) 은 운영 현황 화면.
@Configuration
public class AdminSecurityConfig {

    @Bean
    SecurityFilterChain securityFilterChain(
            HttpSecurity http,
            AdminOriginVerificationFilter adminOriginVerificationFilter,
            AdminLoginRateLimitFilter adminLoginRateLimitFilter
    ) throws Exception {
        http
                .authorizeHttpRequests(auth -> auth
                        .requestMatchers("/", "/upload", "/maintenance").hasAnyRole("ADMIN", "SUPER_ADMIN")
                        .requestMatchers(
                                "/login",
                                "/css/**", "/js/**", "/images/**",
                                "/admin/health",
                                "/actuator/health",
                                "/actuator/info"
                        ).permitAll()
                        .requestMatchers(
                                "/accessory-render-profiles",
                                "/admin/character-accessory-render-profiles/**",
                                // 관측 화면(page)과 API 를 함께 명시 - AdminRole 이 두 역할뿐이라 실질 격차는
                                // 없지만 accessory-render-profiles 전례처럼 화면도 매처에 둔다.
                                "/feedback",
                                "/admin/suggestions", "/admin/suggestions/**",
                                "/admin/updates", "/admin/updates/**",
                                "/recommendations",
                                "/admin/recommendations/**",
                                "/admin/notification-digests/**",
                                "/notification-campaigns",
                                "/admin/notification-campaigns",
                                "/admin/notification-campaigns/**",
                                "/users",
                                "/user-activities",
                                "/admin/user-activities/**",
                                "/admin/retention/**"
                        ).hasAnyRole("ADMIN", "SUPER_ADMIN")
                        .anyRequest().authenticated()
                )
                // 일괄 적재(catalog/슬롯/악세사리 렌더 프로필)·재화 지급은 curl/스크립트로 호출
                // → CSRF 제외 (MVP, 인증은 유지). 카탈로그 토글 등 화면용 API 는 CSRF 를 유지해야
                // 하므로 import 경로만 정확히 지정한다.
                .csrf(csrf -> csrf.ignoringRequestMatchers(
                        "/admin/catalog/import", "/admin/catalog/character-accessories/import",
                        "/admin/items/slots/import", "/admin/users/*/wallets/grant",
                        "/admin/users/*/characters/grant", "/admin/banned-words/import",
                        "/admin/character-accessory-render-profiles/import",
                        "/admin/attendance-events"))
                .formLogin(form -> form
                        .loginPage("/login")
                        .defaultSuccessUrl("/", true)
                        .permitAll()
                )
                .logout(logout -> logout
                        .logoutSuccessUrl("/login?logout")
                        .permitAll()
                )
                .addFilterBefore(adminOriginVerificationFilter, UsernamePasswordAuthenticationFilter.class)
                .addFilterAfter(adminLoginRateLimitFilter, AdminOriginVerificationFilter.class);

        return http.build();
    }

    @Bean
    PasswordEncoder passwordEncoder() {
        return new BCryptPasswordEncoder();
    }

    @Bean
    AdminOriginVerificationFilter adminOriginVerificationFilter(
            @Value("${admin.origin-secret:}") String originSecret
    ) {
        return new AdminOriginVerificationFilter(originSecret);
    }

    @Bean
    AdminLoginRateLimitFilter adminLoginRateLimitFilter() {
        return new AdminLoginRateLimitFilter();
    }
}
