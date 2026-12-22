package ru.fcref.system.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.exc.InvalidFormatException;
import java.time.Instant;
import java.util.ArrayList;
import java.util.EnumSet;
import java.util.List;
import java.util.Map;
import java.util.stream.Stream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.EnumSource;
import org.junit.jupiter.params.provider.MethodSource;

class DomainContractTest {

    private static final Instant NOW = Instant.parse("2026-01-02T03:04:05Z");
    private static final Instant LATER = NOW.plusSeconds(60);

    @Test
    void invitationLinksCandidateToIssuerAndActivationTime() {
        Invitation link = new Invitation("i", "token", "m", "note", NOW, LATER, InvitationStatus.ACTIVE);
        assertThat(link.getStatus()).isEqualTo(InvitationStatus.ACTIVE);
        assertThat(link.getActivatedAt()).isNull();
        assertThat(link.getActivatedByCandidateId()).isNull();
        link.activate("c", NOW.plusSeconds(1));
        assertThat(link.getStatus()).isEqualTo(InvitationStatus.ACTIVATED);
        assertThat(link.getActivatedAt()).isEqualTo(NOW.plusSeconds(1));
        assertThat(link.getActivatedByCandidateId()).isEqualTo("c");
        assertThat(link.getAuthorUserId()).isEqualTo("m");
        assertThat(link.getExpiresAt()).isEqualTo(LATER);
    }

    @Test
    void submissionClearsOnlyDecisionFieldsForTheNewAttempt() {
        StageProgress progress = stage("task");
        progress.assignInterviewer("p");
        progress.submit("v1", NOW);
        assertThat(progress.getState()).isEqualTo(StageState.SUBMITTED);
        progress.decide(Verdict.RETRY, "explain", "p", LATER);
        assertThat(progress.getVerdict()).isEqualTo(Verdict.RETRY);
        assertThat(progress.getReport()).isEqualTo("explain");
        assertThat(progress.getDecidedByUserId()).isEqualTo("p");
        assertThat(progress.getDecidedAt()).isEqualTo(LATER);
        progress.setAttemptNumber(2);
        progress.setState(StageState.RETRY);
        progress.submit("v2", LATER.plusSeconds(1));
        assertThat(progress.getSubmittedAt()).isEqualTo(LATER.plusSeconds(1));
        assertThat(progress.getSubmittedResult()).isEqualTo("v2");
        assertThat(progress.getAttemptNumber()).isEqualTo(2);
        assertThat(progress.getState()).isEqualTo(StageState.SUBMITTED);
        assertThat(progress.getAssignedInterviewerUserId()).isEqualTo("p");
        assertThat(progress.getVerdict()).isNull();
        assertThat(progress.getReport()).isNull();
        assertThat(progress.getDecidedAt()).isNull();
        assertThat(progress.getDecidedByUserId()).isNull();
    }

    @Test
    void candidateFindsStageByIdAndRetainsClosedCases() {
        Candidate candidate = new Candidate("c", "Test", "u", "i", "m", NOW, CandidateStatus.IN_PROGRESS, "two");
        assertThat(candidate.currentStage()).isEmpty();
        StageProgress second = stage("two");
        candidate.getStages().addAll(List.of(stage("one"), second));
        assertThat(candidate.currentStage()).containsSame(second);
        VotingSession session = new VotingSession("s", "two", "p", NOW, LATER, 50);
        candidate.getVotingSessions().add(session);
        BlockRecord block = new BlockRecord("b", "p", "review", "missing", NOW);
        candidate.getBlocks().add(block);
        assertThat(candidate.activeBlock()).containsSame(block);
        assertThat(candidate.openVotingSession()).containsSame(session);
        block.resolve("a", "provided", LATER);
        session.close(false, "a", LATER);
        assertThat(candidate.activeBlock()).isEmpty();
        assertThat(candidate.openVotingSession()).isEmpty();
        assertThat(candidate.getBlocks()).containsExactly(block);
        assertThat(candidate.getVotingSessions()).containsExactly(session);
        Complaint complaint = new Complaint("k", "p", "objection", LATER);
        candidate.getComplaints().add(complaint);
        assertThat(candidate.getComplaints()).extracting(Complaint::actorUserId).containsExactly("p");
        assertThat(complaint.reason()).isEqualTo("objection");
        assertThat(complaint.createdAt()).isEqualTo(LATER);
        ActivationResult result = new ActivationResult(candidate, "login", "one-time");
        assertThat(result.candidate().getCandidateUserId()).isEqualTo("u");
        assertThat(result.username()).isEqualTo("login");
        assertThat(result.password()).isEqualTo("one-time");
    }

    @Test
    void closingVotePreservesVoterAndDecisionEvidence() {
        VotingSession session = new VotingSession("s", "stage", "reviewer", NOW, LATER, 50);
        assertThat(session.getStatus()).isEqualTo(VoteStatus.OPEN);
        assertThat(session.getVotes()).isEmpty();
        assertThat(session.getAccepted()).isNull();
        Vote vote = new Vote("v", "p", VoteChoice.SUPPORT, "complete", NOW);
        session.addVote(vote);
        assertThat(session.hasVoteFrom("p")).isTrue();
        assertThat(session.hasVoteFrom("q")).isFalse();
        session.close(true, "a", LATER);
        assertThat(session.getStatus()).isEqualTo(VoteStatus.CLOSED);
        assertThat(session.getAccepted()).isTrue();
        assertThat(session.getClosedByUserId()).isEqualTo("a");
        assertThat(session.getClosedAt()).isEqualTo(LATER);
        assertThat(session.getVotes()).containsExactly(vote);
        assertThat(vote.choice()).isEqualTo(VoteChoice.SUPPORT);
        assertThat(vote.reason()).isEqualTo("complete");
        assertThat(vote.createdAt()).isEqualTo(NOW);
    }

    @Test
    void resolvingBlockDoesNotOverwriteItsAuthorOrReason() {
        BlockRecord block = new BlockRecord("b", "p", "review", "missing", NOW);
        assertThat(block.isActive()).isTrue();
        assertThat(block.getResolvedAt()).isNull();
        block.resolve("a", "provided", LATER);
        assertThat(block.isActive()).isFalse();
        assertThat(block.getReason()).isEqualTo("missing");
        assertThat(block.getActorUserId()).isEqualTo("p");
        assertThat(block.getCreatedAt()).isEqualTo(NOW);
        assertThat(block.getResolvedByUserId()).isEqualTo("a");
        assertThat(block.getResolutionReason()).isEqualTo("provided");
        assertThat(block.getResolvedAt()).isEqualTo(LATER);
    }

    @ParameterizedTest
    @EnumSource(StageType.class)
    void regulationCopiesRulesInOrderAndRetainsThemOnDeactivation(StageType type) {
        boolean submission = type == StageType.FORM || type == StageType.TASK;
        SelectionStage first = new SelectionStage("a", "A", type, 2, 7, 55, "criteria", submission);
        SelectionStage last = new SelectionStage("b", "B", StageType.INTERVIEW, 1, 3, 80, "talk", false);
        List<SelectionStage> rules = new ArrayList<>(List.of(first, last));
        SelectionRegulation regulation = new SelectionRegulation("r", "R", "", NOW, "a", rules, true);
        rules.clear();
        assertThat(regulation.isActive()).isTrue();
        regulation.setActive(false);
        assertThat(regulation.isActive()).isFalse();
        assertThat(regulation.getStages()).containsExactly(first, last);
        assertThat(first.type()).isEqualTo(type);
        assertThat(first.attemptLimit()).isEqualTo(2);
        assertThat(first.dueDays()).isEqualTo(7);
        assertThat(first.thresholdPercent()).isEqualTo(55);
        assertThat(first.requiresSubmission()).isEqualTo(submission);
    }

    @Test
    void accountKeepsItsOwnRoleSet() {
        EnumSet<Role> input = EnumSet.of(Role.MEMBER);
        UserAccount user = new UserAccount("m", "login", "User", input);
        input.clear();
        user.assignRole(Role.MODERATOR);
        user.assignRole(Role.MODERATOR);
        assertThat(user.getRoles()).containsExactlyInAnyOrder(Role.MODERATOR, Role.MEMBER);
        user.revokeRole(Role.MODERATOR);
        assertThat(user.hasRole(Role.MODERATOR)).isFalse();
        assertThat(user.getRoles()).containsExactly(Role.MEMBER);
    }

    @Test
    void eventLinksActorCandidateAndAggregate() {
        EventRecord event = new EventRecord("evt", EventType.VOTE_CAST, "p", "c", "s", Map.of("choice", "SUPPORT"), NOW);
        assertThat(event.type()).isEqualTo(EventType.VOTE_CAST);
        assertThat(event.actorUserId()).isEqualTo("p");
        assertThat(event.candidateId()).isEqualTo("c");
        assertThat(event.aggregateId()).isEqualTo("s");
        assertThat(event.occurredAt()).isEqualTo(NOW);
        assertThat(event.details()).containsEntry("choice", "SUPPORT");
    }

    private static Stream<Class<?>> enumTypes() {
        return Stream.of(Role.class, StageType.class, VoteChoice.class, Verdict.class, EventType.class,
                CandidateStatus.class, InvitationStatus.class, StageState.class, VoteStatus.class);
    }

    @ParameterizedTest
    @MethodSource("enumTypes")
    void apiEnumsUseExactNamesAndRejectUnknownValues(Class<?> type) throws Exception {
        ObjectMapper mapper = new ObjectMapper();
        for (Object value : type.getEnumConstants()) {
            String json = mapper.writeValueAsString(value);
            assertThat(json).isEqualTo("\"" + ((Enum<?>) value).name() + "\"");
            assertThat(mapper.readValue(json, type)).isSameAs(value);
        }
        assertThatThrownBy(() -> mapper.readValue("\"__UNKNOWN__\"", type)).isInstanceOf(InvalidFormatException.class);
    }

    private static StageProgress stage(String id) {
        return new StageProgress("progress-" + id, id, id, StageType.TASK, 2, StageState.AVAILABLE, 1);
    }
}
