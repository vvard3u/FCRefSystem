package ru.fcref.system.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.Mockito.clearInvocations;
import static org.mockito.Mockito.inOrder;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import java.time.Clock;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.Optional;
import java.util.Set;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.InOrder;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import ru.fcref.system.config.AppProperties;
import ru.fcref.system.domain.EventType;
import ru.fcref.system.domain.Invitation;
import ru.fcref.system.domain.InvitationStatus;
import ru.fcref.system.domain.Role;
import ru.fcref.system.domain.UserAccount;

class SelectionPolicyTest {

    private static final Instant START = Instant.parse("2026-03-01T10:15:00Z");
    private final UserAccount member = new UserAccount("m", "member", "Tester", Set.of(Role.MEMBER));
    private final UserDirectory users = mock(UserDirectory.class);
    private final SelectionStateRepository repository = mock(SelectionStateRepository.class);
    private final Clock clock = mock(Clock.class);
    private SelectionService service;

    @BeforeEach
    void configure() {
        when(users.listUsers()).thenReturn(List.of(member));
        when(users.findById("m")).thenReturn(Optional.of(member));
        when(users.findByUsername("member")).thenReturn(Optional.of(member));
        when(clock.instant()).thenReturn(START);
        AppProperties properties = new AppProperties();
        assertThat(properties.getInvitationTtlDays()).isEqualTo(30);
        assertThat(properties.getMemberInvitationQuota()).isEqualTo(3);
        properties.setMemberInvitationQuota(2);
        properties.setInvitationTtlDays(1);
        service = new SelectionService(properties, users, clock, repository);
        clearInvocations(repository);
    }

    @Test
    void currentUserRequiresVerifiedNameAndExistingAccount() {
        CurrentUserService current = new CurrentUserService(users);
        denied(() -> current.requireCurrent(null), "ACCESS_DENIED");
        denied(() -> current.requireCurrent(UsernamePasswordAuthenticationToken.unauthenticated("member", "")), "ACCESS_DENIED");
        denied(() -> current.requireCurrent(authenticated("unknown")), "USER_NOT_FOUND");
        assertThat(current.requireCurrent(authenticated("member"))).isSameAs(member);
    }

    @Test
    void invitationEventPrecedesSnapshotAndRetryDoesNotWriteAgain() {
        Invitation first = service.createInvitation("m", " note ", "req-1");
        assertThat(first.getComment()).isEqualTo("note");
        assertThat(first.getExpiresAt()).isEqualTo(START.plus(1, ChronoUnit.DAYS));
        InOrder order = inOrder(repository);
        order.verify(repository).recordEvent(argThat(e -> e.type() == EventType.INVITATION_CREATED
                && "m".equals(e.actorUserId()) && first.getId().equals(e.aggregateId()) && START.equals(e.occurredAt())));
        order.verify(repository).replaceSnapshot(argThat(s -> s.invitations().equals(List.of(first)) && s.events().size() == 1));
        order.verifyNoMoreInteractions();
        clearInvocations(repository);
        assertThat(service.createInvitation("m", " note ", "req-1").getId()).isEqualTo(first.getId());
        verifyNoInteractions(repository);
        service.createInvitation("m", null, "req-2");
        clearInvocations(repository);
        denied(() -> service.createInvitation("m", "third", "req-3"), "INVITATION_QUOTA_EXHAUSTED");
        assertThat(service.snapshot().events()).hasSize(2);
        verifyNoInteractions(repository);
    }

    @Test
    void cancelledAndExpiredInvitationsCannotRegisterCandidate() {
        Invitation cancelled = service.createInvitation("m", "", "a");
        // The API has no cancel endpoint. Arrange the state at the domain boundary.
        cancelled.setStatus(InvitationStatus.CANCELLED);
        Invitation expired = service.createInvitation("m", "", "b");
        when(clock.instant()).thenReturn(expired.getExpiresAt().plusSeconds(1));
        clearInvocations(repository);
        denied(() -> service.activateInvitation(cancelled.getToken(), "Test"), "INVITATION_NOT_ACTIVE");
        denied(() -> service.activateInvitation(expired.getToken(), "Test"), "INVITATION_EXPIRED");
        assertThat(expired.getStatus()).isEqualTo(InvitationStatus.EXPIRED);
        assertThat(service.snapshot().candidates()).isEmpty();
        assertThat(service.snapshot().events()).extracting("type").containsOnly(EventType.INVITATION_CREATED);
        verifyNoInteractions(repository);
    }

    private static UsernamePasswordAuthenticationToken authenticated(String name) {
        return UsernamePasswordAuthenticationToken.authenticated(name, "", List.of());
    }

    private static void denied(Runnable action, String code) {
        assertThatThrownBy(action::run).isInstanceOf(BusinessRuleException.class)
                .extracting("code").isEqualTo(code);
    }
}
