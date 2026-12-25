package com.triples.rougether.userapi.global.config;

import com.triples.rougether.userapi.activity.filter.UserDailyActivityFilter;
import com.triples.rougether.userapi.activity.service.UserDailyActivityRecorder;
import com.triples.rougether.userapi.global.security.JwtAuthenticationFilter;
import com.triples.rougether.userapi.logingift.filter.LoginGiftAccessFilter;
import com.triples.rougether.userapi.logingift.service.LoginGiftAccessRecorder;
import com.triples.rougether.userapi.global.security.RestAccessDeniedHandler;
import com.triples.rougether.userapi.global.security.RestAuthenticationEntryPoint;
import java.util.List;
import java.util.stream.Stream;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Value;
import lombok.RequiredArgsConstructor;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.config.Customizer;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.authentication.UsernamePasswordAuthenticationFilter;
import org.springframework.web.cors.CorsConfiguration;
import org.springframework.web.cors.CorsConfigurationSource;
import org.springframework.web.cors.UrlBasedCorsConfigurationSource;

@Configuration
@EnableConfigurationProperties(CorsProperties.class)
@RequiredArgsConstructor
public class SecurityConfig {

    private final JwtAuthenticationFilter jwtAuthenticationFilter;
    private final RestAuthenticationEntryPoint authenticationEntryPoint;
    private final RestAccessDeniedHandler accessDeniedHandler;
    private final UserDailyActivityRecorder userDailyActivityRecorder;
    private final LoginGiftAccessRecorder loginGiftAccessRecorder;

    @Bean
    SecurityFilterChain securityFilterChain(HttpSecurity http, ObjectProvider<MaintenanceSchedule> schedule) throws Exception {
        // Security 체인 안에서만 실행되게 Filter bean으로 등록하지 않음(서블릿 필터 이중 등록 방지).
        UserDailyActivityFilter userDailyActivityFilter = new UserDailyActivityFilter(
                userDailyActivityRecorder::record);
        http
                .cors(Customizer.withDefaults())
                .csrf(csrf -> csrf.disable())
                .sessionManagement(session -> session.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                .authorizeHttpRequests(auth -> auth
                        // service-token 검증은 기본 OFF인 AiUserController가 수행함. 일반 JWT로 대체 불가.
                        .requestMatchers("/internal/ai-users/**").permitAll()
                        // 각 컨트롤러에서 Apple 서명 또는 Google Pub/Sub OIDC를 검증함.
                        .requestMatchers(org.springframework.http.HttpMethod.POST,
                                "/api/v1/billing/notifications/apple", "/api/v1/billing/notifications/google").permitAll()
                        .requestMatchers(
                                "/api/v1/health",
                                // 첫 WebSocket 프레임에서 JWT와 채팅방 권한을 검증함.
                                "/api/v1/chat/ws",
                                "/api/v1/auth/**",
                                "/actuator/health",
                                "/actuator/info",
                                "/swagger-ui.html",
                                "/swagger-ui/**",
                                "/v3/api-docs/**",
                                // 초대 링크 랜딩·앱 링크 검증 파일 — 앱 미설치 사용자가 보는 공개 경로.
                                // well-known 은 와일드카드 대신 정확 경로로 - 이후 추가되는 .well-known
                                // 엔드포인트가 의도치 않게 공개되지 않도록.
                                "/i/*",
                                "/h/*",
                                "/.well-known/apple-app-site-association",
                                "/.well-known/assetlinks.json"
                        ).permitAll()
                        .anyRequest().authenticated()
                )
                .exceptionHandling(handling -> handling
                        .authenticationEntryPoint(authenticationEntryPoint)
                        .accessDeniedHandler(accessDeniedHandler)
                )
                .addFilterBefore(jwtAuthenticationFilter, UsernamePasswordAuthenticationFilter.class)
                .addFilterAfter(new LoginGiftAccessFilter(loginGiftAccessRecorder), JwtAuthenticationFilter.class)
                .addFilterAfter(userDailyActivityFilter, LoginGiftAccessFilter.class);

        schedule.ifAvailable(s -> http.addFilterBefore(s.filter(), JwtAuthenticationFilter.class));
        return http.build();
    }

    @Bean
    ChatWebSocketOrigins chatWebSocketOrigins(CorsProperties cors,
            @Value("${chat.websocket.allowed-origins:https://dkfiwkal2ezg9.cloudfront.net}")
            List<String> nativeOrigins) {
        return new ChatWebSocketOrigins(Stream.concat(cors.allowedOrigins().stream(), nativeOrigins.stream())
                .map(String::trim).filter(origin -> !origin.isEmpty()).distinct().toList());
    }

    @Bean
    CorsConfigurationSource corsConfigurationSource(CorsProperties corsProperties, ChatWebSocketOrigins chatOrigins) {
        CorsConfiguration configuration = new CorsConfiguration();
        // 출처 목록은 설정(cors.allowed-origins)이 소유함 — 웹앱 도메인이 늘 때 코드 배포 없이 환경변수로 바꿈.
        configuration.setAllowedOrigins(corsProperties.allowedOrigins());
        configuration.setAllowedMethods(List.of("GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"));
        configuration.setAllowedHeaders(List.of("Authorization", "Content-Type", "Accept", "Origin"));
        configuration.setAllowCredentials(true);
        configuration.setMaxAge(3600L);

        UrlBasedCorsConfigurationSource source = new UrlBasedCorsConfigurationSource();
        // 핸들러 전에 Security CorsFilter가 handshake를 검사하므로 정확 경로에 같은 정책을 적용한다.
        CorsConfiguration chat = new CorsConfiguration(configuration);
        chat.setAllowedOrigins(chatOrigins.allowedOrigins());
        chat.setAllowedMethods(List.of("GET", "OPTIONS"));
        source.registerCorsConfiguration("/api/v1/chat/ws", chat);
        source.registerCorsConfiguration("/api/**", configuration);
        return source;
    }
}
