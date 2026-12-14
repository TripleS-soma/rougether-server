package com.triples.rougether.userapi.global.alert;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;

import com.triples.rougether.domain.member.entity.User;
import com.triples.rougether.domain.member.repository.UserRepository;
import com.triples.rougether.userapi.bugreport.dto.BugReportResponse;
import com.triples.rougether.userapi.bugreport.service.BugReportService;
import com.triples.rougether.userapi.feedback.dto.SuggestionResponse;
import com.triples.rougether.userapi.feedback.service.FeedbackService;
import java.util.ArrayList;
import java.util.List;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

// 제보 알림은 저장이 커밋된 뒤에만 나가야 한다 - 롤백된 제보로 알림이 가면 운영자가 없는 글을 찾게 됨.
// 실제 커밋 경계로 검증(테스트 트랜잭션 없음). 실행 환경에 봇 토큰이 잡혀 있어도 운영 방으로
// 테스트 알림이 나가지 않도록 토큰·방을 빈 값으로 고정한다.
@SpringBootTest(properties = {"operations.webex.bot-token=", "operations.webex.room-id="})
class UserReportAlertCommitBoundaryTest {

    @Autowired private FeedbackService feedbackService;
    @Autowired private BugReportService bugReportService;
    @Autowired private UserRepository userRepository;
    @Autowired private PlatformTransactionManager transactionManager;
    @Autowired private JdbcTemplate jdbc;

    @MockitoSpyBean
    private WebexUserReportAlertNotifier notifier;

    private final List<Long> createdUserIds = new ArrayList<>();
    private User user;

    @BeforeEach
    void setUp() {
        user = userRepository.save(User.signUp("report-alert-" + System.nanoTime() + "@rougether.dev"));
        createdUserIds.add(user.getId());
    }

    @AfterEach
    void tearDown() {
        // suggestions 는 users FK cascade 로 함께 지워지지만 bug_reports 는 아니라 먼저 지운다.
        createdUserIds.forEach(id -> {
            jdbc.update("delete from bug_reports where user_id = ?", id);
            jdbc.update("delete from users where id = ?", id);
        });
    }

    @Test
    void 커밋된_건의는_알림으로_전달된다() {
        SuggestionResponse saved = feedbackService.submit(user.getId(), "다크 모드", "밤에 눈이 부셔요");

        verify(notifier, times(1)).onSubmitted(
                UserReportSubmitted.suggestion(saved.id(), user.getId(), "다크 모드", "밤에 눈이 부셔요"));
    }

    @Test
    void 롤백된_건의는_알림으로_전달되지_않는다() {
        new TransactionTemplate(transactionManager).executeWithoutResult(status -> {
            feedbackService.submit(user.getId(), "다크 모드", "밤에 눈이 부셔요");
            status.setRollbackOnly();
        });

        verify(notifier, never()).onSubmitted(any());
    }

    @Test
    void 커밋된_버그_제보는_알림으로_전달된다() {
        BugReportResponse saved = bugReportService.submit(user.getId(),
                "완료 버튼 안 눌림", "오늘 탭에서 안 됩니다", "1.5.6", "iPhone 15 / iOS 18", null);

        verify(notifier, times(1)).onSubmitted(UserReportSubmitted.bugReport(saved.bugReportId(), user.getId(),
                "완료 버튼 안 눌림", "오늘 탭에서 안 됩니다", "1.5.6", "iPhone 15 / iOS 18", 0));
    }

    @Test
    void 롤백된_버그_제보는_알림으로_전달되지_않는다() {
        new TransactionTemplate(transactionManager).executeWithoutResult(status -> {
            bugReportService.submit(user.getId(), "완료 버튼 안 눌림", "오늘 탭에서 안 됩니다", null, null, null);
            status.setRollbackOnly();
        });

        verify(notifier, never()).onSubmitted(any());
    }
}
