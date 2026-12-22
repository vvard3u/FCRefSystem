package ru.fcref.system.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatCode;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.anySet;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import java.time.Clock;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.Optional;
import java.util.Set;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import ru.fcref.system.config.AppProperties;
import ru.fcref.system.domain.Candidate;
import ru.fcref.system.domain.CandidateStatus;
import ru.fcref.system.domain.EventType;
import ru.fcref.system.domain.Invitation;
import ru.fcref.system.domain.Role;
import ru.fcref.system.domain.UserAccount;
import ru.fcref.system.domain.Verdict;
import ru.fcref.system.domain.VoteChoice;
import ru.fcref.system.domain.VotingSession;

/** Acceptance checks against SAD sections 4.5, 5.6 and 6. */
class SelectionBoundariesIT {

    private final Clock clock = mock(Clock.class);
    private SelectionService service;

    @BeforeEach
    void configure() {
        when(clock.instant()).thenReturn(Instant.parse("2026-02-01T00:00:00Z"));
        UserDirectory users = mock(UserDirectory.class);
        UserAccount candidate = new UserAccount("c", "C", Set.of(Role.CANDIDATE));
        List<UserAccount> accounts = List.of(candidate,
                new UserAccount("member", "M", Set.of(Role.MEMBER)),
                new UserAccount("reviewer", "P", Set.of(Role.MEMBER, Role.PRIVILEGED_MEMBER)),
                new UserAccount("admin", "A", Set.of(Role.ADMIN)));
        when(users.listUsers()).thenReturn(accounts);
        for (UserAccount user : accounts) {
            when(users.findById(user.getId())).thenReturn(Optional.of(user));
        }
        when(users.createUser(anyString(), anyString(), anyString(), anyString(), anySet())).thenReturn(candidate);
        service = new SelectionService(new AppProperties(), users, clock);
    }

    @Test
    void invitationIsUsableOneSecondBeforeDeadline() {
        Invitation link = service.createInvitation("member", "", "req");
        when(clock.instant()).thenReturn(link.getExpiresAt().minusSeconds(1));
        assertThat(service.activateInvitation(link.getToken(), "Applicant").candidate().getInvitationId()).isEqualTo(link.getId());
    }

    @Test
    void exactExpirationRefusesRegistration() {
        Invitation link = service.createInvitation("member", "", "req");
        when(clock.instant()).thenReturn(link.getExpiresAt());
        assertThatThrownBy(() -> service.activateInvitation(link.getToken(), "Applicant"))
                .isInstanceOf(BusinessRuleException.class).extracting("code").isEqualTo("INVITATION_EXPIRED");
        assertThat(service.snapshot().candidates()).isEmpty();
    }

    @Test
    void expiredInvitationsNoLongerConsumeQuota() {
        Invitation first = service.createInvitation("member", "", "a");
        service.createInvitation("member", "", "b");
        service.createInvitation("member", "", "c");
        when(clock.instant()).thenReturn(first.getExpiresAt().plusSeconds(1));
        assertThatCode(() -> service.createInvitation("member", "", "d"))
                .as("Expired invitations must release the member's quota").doesNotThrowAnyException();
        assertThat(service.snapshot().invitations()).extracting("id").doesNotHaveDuplicates();
    }

    @Test
    void exactAttemptDeadlineRefusesNewSubmission() {
        Invitation link = service.createInvitation("member", "", "invite");
        Candidate c = service.activateInvitation(link.getToken(), "Applicant").candidate();
        int events = service.snapshot().events().size();
        when(clock.instant()).thenReturn(Instant.parse("2026-02-08T00:00:00Z"));
        assertThatThrownBy(() -> service.submitStageResult("c", c.getId(), "late", "upload"))
                .isInstanceOf(BusinessRuleException.class).extracting("code").isEqualTo("STAGE_EXPIRED");
        assertThat(c.currentStage().orElseThrow().getSubmittedAt()).isNull();
        assertThat(service.snapshot().events()).hasSize(events);
    }

    @Test
    void submissionOneSecondBeforeDeadlineCanBeReplayedAfterIt() {
        Invitation link = service.createInvitation("member", "", "invite");
        Candidate c = service.activateInvitation(link.getToken(), "Applicant").candidate();
        Instant accepted = Instant.parse("2026-02-07T23:59:59Z");
        when(clock.instant()).thenReturn(accepted);
        service.submitStageResult("c", c.getId(), "work", "upload");
        int events = service.snapshot().events().size();
        when(clock.instant()).thenReturn(accepted.plusSeconds(2));
        assertThat(service.submitStageResult("c", c.getId(), "work", "upload").getSubmittedAt()).isEqualTo(accepted);
        assertThat(service.snapshot().events()).hasSize(events);
    }

    @Test
    void firstDeadlineUsesTheAssignmentEventTime() {
        Invitation link = service.createInvitation("member", "", "invite");
        Instant start = Instant.parse("2026-02-01T00:00:00Z");
        when(clock.instant()).thenAnswer(call -> start.plusSeconds(service.snapshot().events().size()));
        Candidate c = service.activateInvitation(link.getToken(), "Applicant").candidate();
        Instant assigned = service.snapshot().events().stream()
                .filter(event -> event.type() == EventType.STAGE_ASSIGNED).findFirst().orElseThrow().occurredAt();
        assertThat(c.currentStage().orElseThrow().getDueAt()).isEqualTo(assigned.plus(7, ChronoUnit.DAYS));
    }

    @Test
    void retryStartsAtTheVerdictEvenAfterTheFirstDeadline() {
        Candidate c = voting();
        service.castVote("reviewer", c.getId(), VoteChoice.SUPPORT, "complete");
        service.closeVote("admin", c.getId());
        service.submitStageResult("c", c.getId(), "first", "attempt1");
        Instant decision = c.currentStage().orElseThrow().getDueAt().plusSeconds(1);
        when(clock.instant()).thenReturn(decision);
        service.recordVerdict("reviewer", c.getId(), Verdict.RETRY, "revise");
        assertThat(c.currentStage().orElseThrow().getDueAt()).isEqualTo(decision.plus(7, ChronoUnit.DAYS));
        assertThat(service.submitStageResult("c", c.getId(), "second", "attempt2").getAttemptNumber()).isEqualTo(2);
        assertThat(service.submitStageResult("c", c.getId(), "first", "attempt1").getAttemptNumber()).isEqualTo(1);
        assertThat(c.currentStage().orElseThrow().getSubmittedResult()).isEqualTo("second");
    }

    @Test
    void expiredWorkEndsOnceWithoutAClaimedVerdict() {
        Invitation link = service.createInvitation("member", "", "late");
        Candidate card = service.activateInvitation(link.getToken(), "Applicant").candidate();
        var stage = card.currentStage().orElseThrow();
        when(clock.instant()).thenReturn(stage.getDueAt().minusSeconds(1));
        service.checkDeadlines();
        assertThat(card.getStatus()).isEqualTo(CandidateStatus.IN_PROGRESS);
        when(clock.instant()).thenReturn(stage.getDueAt());
        service.checkDeadlines();
        service.checkDeadlines();
        assertThat(card.getStatus()).isEqualTo(CandidateStatus.FAILED);
        assertThat(stage.getVerdict()).isNull();
        assertThat(service.snapshot().events()).filteredOn(e -> e.type() == EventType.STAGE_EXPIRED).hasSize(1);
        assertThatThrownBy(() -> service.submitStageResult("c", card.getId(), "late", "late"))
                .isInstanceOf(BusinessRuleException.class).extracting("code").isEqualTo("STAGE_EXPIRED");
    }

    @Test
    void automaticCloseUsesTheVotesOnlyOnceAndSkipsBlockedCards() {
        Candidate card = voting();
        VotingSession vote = card.openVotingSession().orElseThrow();
        service.castVote("reviewer", card.getId(), VoteChoice.SUPPORT, "ok");
        when(clock.instant()).thenReturn(vote.getClosesAt().minusSeconds(1));
        service.checkDeadlines();
        assertThat(card.openVotingSession()).isPresent();
        service.blockCandidate("admin", card.getId(), "review", "pending");
        when(clock.instant()).thenReturn(vote.getClosesAt());
        service.checkDeadlines();
        assertThat(card.openVotingSession()).isPresent();
        service.unblockCandidate("admin", card.getId(), "approved");
        service.checkDeadlines();
        service.checkDeadlines();
        assertThat(vote.getAccepted()).isTrue();
        assertThat(vote.getClosedByUserId()).isNull();
        assertThat(service.snapshot().events()).filteredOn(e -> e.type() == EventType.VOTE_CLOSED).hasSize(1);
        assertThatThrownBy(() -> service.closeVote("admin", card.getId())).isInstanceOf(BusinessRuleException.class);
    }

    @Test
    void exactCloseTimeRefusesNewVotes() {
        Candidate candidate = voting();
        VotingSession session = candidate.openVotingSession().orElseThrow();
        when(clock.instant()).thenReturn(session.getClosesAt());
        assertThatThrownBy(() -> service.castVote("reviewer", candidate.getId(), VoteChoice.SUPPORT, "complete"))
                .isInstanceOf(BusinessRuleException.class);
        assertThat(session.getVotes()).isEmpty();
    }

    @Test
    void blockImmediatelySuspendsVoting() {
        Candidate c = voting();
        service.blockCandidate("reviewer", c.getId(), "review", "missing");
        int before = service.snapshot().events().size();
        assertThatThrownBy(() -> service.castVote("reviewer", c.getId(), VoteChoice.SUPPORT, "complete"))
                .isInstanceOf(BusinessRuleException.class);
        assertThat(service.snapshot().events()).hasSize(before);
        assertThat(c.openVotingSession().orElseThrow().getVotes()).isEmpty();
    }

    @Test
    void cannotCloseWhileBlocked() {
        Candidate c = voting();
        service.castVote("reviewer", c.getId(), VoteChoice.SUPPORT, "complete");
        service.blockCandidate("reviewer", c.getId(), "review", "missing");
        assertThatThrownBy(() -> service.closeVote("admin", c.getId())).isInstanceOf(BusinessRuleException.class);
        assertThat(c.getStatus()).isEqualTo(CandidateStatus.BLOCKED);
        assertThat(c.openVotingSession()).isPresent();
    }

    private Candidate voting() {
        Invitation link = service.createInvitation("member", "", "req");
        Candidate c = service.activateInvitation(link.getToken(), "Applicant").candidate();
        service.submitStageResult("c", c.getId(), "work", "upload");
        service.recordVerdict("reviewer", c.getId(), Verdict.PASSED, "complete");
        assertThat(c.getStatus()).isEqualTo(CandidateStatus.VOTING);
        return c;
    }
}
