package ru.fcref.system.service;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.sql.Timestamp;
import java.time.temporal.ChronoUnit;
import java.util.UUID;
import java.util.function.Supplier;
import org.springframework.transaction.annotation.Propagation;
import ru.fcref.system.domain.EventType;
import ru.fcref.system.domain.StageState;
import java.time.Instant;
import java.util.List;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;
import ru.fcref.system.domain.BlockRecord;
import ru.fcref.system.domain.Candidate;
import ru.fcref.system.domain.Complaint;
import ru.fcref.system.domain.EventRecord;
import ru.fcref.system.domain.Invitation;
import ru.fcref.system.domain.SelectionRegulation;
import ru.fcref.system.domain.SelectionStage;
import ru.fcref.system.domain.StageProgress;
import ru.fcref.system.domain.Vote;
import ru.fcref.system.domain.VotingSession;

@Repository
public class JdbcSelectionStateRepository implements SelectionStore {

    private final JdbcTemplate jdbcTemplate;
    private final ObjectMapper objectMapper;

    @Override
    public TaskCatalog tasks() {
        return new TaskCatalog(jdbcTemplate);
    }

    public JdbcSelectionStateRepository(JdbcTemplate jdbcTemplate, ObjectMapper objectMapper) {
        this.jdbcTemplate = jdbcTemplate;
        this.objectMapper = objectMapper;
    }

    @Override
    @Transactional
    public <T> T transact(Supplier<T> command) {
        return command.get();
    }

    @Override
    @Transactional(readOnly = true)
    public SelectionSnapshot load() {
        return new JdbcSelectionReader(jdbcTemplate, objectMapper).load();
    }

    @Override
    @Transactional
    public void initialize(SelectionRegulation regulation) {
        insertRegulation(regulation);
    }

    @Override
    public String replay(String scope, String requestId, String payload) {
        return jdbcTemplate.query("select payload_hash,result_ref from processed_commands where scope=? and request_id=?",
                rs -> {
                    if (!rs.next()) {
                        return null;
                    }
                    if (!MessageDigest.isEqual(digest(payload), rs.getBytes(1))) {
                        throw new BusinessRuleException("REQUEST_CONFLICT", "С этим ключом уже приняты другие данные");
                    }
                    return rs.getString(2);
                }, scope, requestId);
    }

    @Override
    public StageProgress submission(StageProgress stage, int attempt) {
        return jdbcTemplate.queryForObject("""
                select due_at, submitted_result, submitted_at from stage_attempts
                where progress_id=? and attempt_number=?
                """, (rs, row) -> {
                    StageProgress original = stage.view(false);
                    original.setAttemptNumber(attempt);
                    original.setDueAt(rs.getTimestamp("due_at").toInstant());
                    original.submit(rs.getString("submitted_result"), rs.getTimestamp("submitted_at").toInstant());
                    return original;
                }, stage.getId(), attempt);
    }

    @Override
    public void remember(String scope, String requestId, String payload, String result, Instant time) {
        jdbcTemplate.update("""
                insert into processed_commands(id,scope,request_id,payload_hash,result_ref,created_at)
                values (?,?,?,?,?,?)
                """, UUID.randomUUID().toString(), scope, requestId, digest(payload), result, timestamp(time));
    }

    static byte[] digest(String value) {
        try {
            return MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    @Override
    @Transactional(propagation = Propagation.MANDATORY)
    public void saveChange(EventRecord event, Candidate card, Invitation link, SelectionRegulation rules) {
        if (card != null && event.type() != EventType.CANDIDATE_REGISTERED && event.type() != EventType.INVITATION_ACTIVATED) {
            jdbcTemplate.update("update candidates set status=?, current_stage_id=?, regulation_id=?, status_before_block=? where id=?",
                    card.getStatus().name(), card.getCurrentStageId(), card.getRegulationId(),
                    card.previousStatus() == null ? null : card.previousStatus().name(), card.getId());
        }
        switch (event.type()) {
            case REGULATION_CHANGED -> {
                jdbcTemplate.update("update selection_regulations set active=false where active=true");
                insertRegulation(rules);
            }
            case INVITATION_CREATED -> insertInvitation(link);
            case INVITATION_CANCELLED -> jdbcTemplate.update("update invitations set status=? where id=?",
                    link.getStatus().name(), link.getId());
            case INVITATION_ACTIVATED -> jdbcTemplate.update("""
                    update invitations set status=?, activated_by_candidate_id=?, activated_at=? where id=?
                    """, link.getStatus().name(), card.getId(), timestamp(link.getActivatedAt()), link.getId());
            case CANDIDATE_REGISTERED -> insertCandidate(card);
            case STAGE_ASSIGNED -> {
                StageProgress progress = card.currentStage().orElseThrow();
                if (card.getStages().size() > 1) {
                    insertStageProgress(card.getId(), progress);
                }
                startAttempt(progress, event.occurredAt());
            }
            case STAGE_RESULT_SUBMITTED, VERDICT_RECORDED -> saveAttempt(card, rules, event);
            case STAGE_EXPIRED -> updateProgress(card.currentStage().orElseThrow());
            case VOTE_OPENED -> insertVotingSession(card.getId(), card.openVotingSession().orElseThrow());
            case VOTE_CAST -> {
                VotingSession vote = card.openVotingSession().orElseThrow();
                insertVote(vote.getId(), vote.getVotes().get(vote.getVotes().size() - 1));
            }
            case VOTE_WITHDRAWN -> {
                // The event retains the original vote. Only current votes participate in the tally.
                int changed = jdbcTemplate.update("delete from votes where id=? and voting_session_id=? and voter_user_id=?",
                        event.details().get("voteId"), event.aggregateId(), event.actorUserId());
                if (changed != 1) {
                    throw new IllegalStateException("Vote changed before withdrawal");
                }
            }
            case VOTE_CLOSED -> {
                VotingSession session = card.getVotingSessions().stream()
                        .filter(v -> v.getId().equals(event.aggregateId())).findFirst().orElseThrow();
                jdbcTemplate.update("""
                        update voting_sessions set status=?, accepted=?, closed_at=?, closed_by_user_id=? where id=?
                        """, session.getStatus().name(), session.getAccepted(), timestamp(session.getClosedAt()),
                        session.getClosedByUserId(), session.getId());
                card.getStages().stream().filter(p -> p.getStageId().equals(session.getStageId()))
                        .findFirst().ifPresent(this::updateProgress);
            }
            case COMPLAINT_CREATED -> insertComplaint(card.getId(), card.getComplaints().get(card.getComplaints().size() - 1));
            case CANDIDATE_BLOCKED -> insertBlock(card.getId(), card.activeBlock().orElseThrow());
            case CANDIDATE_UNBLOCKED -> {
                BlockRecord block = card.getBlocks().get(card.getBlocks().size() - 1);
                jdbcTemplate.update("""
                        update block_records set active=false,resolved_by_user_id=?,resolution_reason=?,resolved_at=? where id=?
                        """, block.getResolvedByUserId(), block.getResolutionReason(), timestamp(block.getResolvedAt()), block.getId());
            }
            case ROLE_ASSIGNED, ROLE_REVOKED, TASK_CREATED, TASK_ARCHIVED -> {
                // UserDirectory or TaskCatalog has already written the change in the same transaction.
            }
        }
        recordEvent(event);
    }

    private void updateProgress(StageProgress stage) {
        jdbcTemplate.update("""
                update candidate_stage_progress set state=?,attempt_number=?,submitted_result=?,submitted_at=?,
                verdict=?,report=?,decided_by_user_id=?,decided_at=?,assigned_interviewer_user_id=? where id=?
                """, stage.getState().name(), stage.getAttemptNumber(), stage.getSubmittedResult(), timestamp(stage.getSubmittedAt()),
                stage.getVerdict() == null ? null : stage.getVerdict().name(), stage.getReport(), stage.getDecidedByUserId(),
                timestamp(stage.getDecidedAt()), stage.getAssignedInterviewerUserId(), stage.getId());
    }

    private void startAttempt(StageProgress stage, Instant start) {
        jdbcTemplate.update("""
                insert into stage_attempts(id,progress_id,attempt_number,started_at,due_at) values(?,?,?,?,?)
                """, UUID.randomUUID().toString(), stage.getId(), stage.getAttemptNumber(),
                timestamp(start), timestamp(stage.getDueAt()));
    }

    private void saveAttempt(Candidate card, SelectionRegulation rules, EventRecord event) {
        StageProgress p = card.currentStage().orElseThrow();
        updateProgress(p);
        boolean retry = p.getState() == StageState.RETRY;
        int attempt = p.getAttemptNumber() - (retry ? 1 : 0);
        List<String> ids = jdbcTemplate.queryForList(
                "select id from stage_attempts where progress_id=? and attempt_number=?", String.class, p.getId(), attempt);
        // Existing MVP cards can predate the attempt table. Preserve their current submission.
        String id = ids.isEmpty() ? UUID.randomUUID().toString() : ids.get(0);
        if (ids.isEmpty()) {
            Instant from = p.getSubmittedAt() == null ? event.occurredAt() : p.getSubmittedAt();
            int days = rules.getStages().stream().filter(s -> s.id().equals(p.getStageId())).findFirst().orElseThrow().dueDays();
            jdbcTemplate.update("""
                    insert into stage_attempts(id,progress_id,attempt_number,started_at,due_at) values (?,?,?,?,?)
                    """, id, p.getId(), attempt, timestamp(from), timestamp(from.plus(days, ChronoUnit.DAYS)));
        }
        if (p.getSubmittedAt() != null) {
            jdbcTemplate.update("update stage_attempts set submitted_result=?,submitted_at=? where id=?",
                    p.getSubmittedResult(), timestamp(p.getSubmittedAt()), id);
        }
        if (event.type() == EventType.VERDICT_RECORDED) {
            jdbcTemplate.update("""
                    insert into stage_verdicts(id,attempt_id,verdict,report,decided_by_user_id,decided_at) values(?,?,?,?,?,?)
                    """, UUID.randomUUID().toString(), id, p.getVerdict().name(), p.getReport(),
                    p.getDecidedByUserId(), timestamp(p.getDecidedAt()));
            if (retry) {
                startAttempt(p, p.getDecidedAt());
            }
        }
    }

    @Override
    @Transactional
    public void replaceSnapshot(SelectionSnapshot snapshot) {
        clearStateTables();
        snapshot.regulations().forEach(this::insertRegulation);
        snapshot.invitations().forEach(this::insertInvitation);
        snapshot.candidates().forEach(this::insertCandidate);
    }

    @Override
    public void recordEvent(EventRecord event) {
        jdbcTemplate.update(
                """
                insert into selection_events (
                    id, event_type, actor_user_id, candidate_id, aggregate_id, details, occurred_at
                ) values (?, ?, ?, ?, ?, ?, ?)
                """,
                event.id(),
                event.type().name(),
                event.actorUserId(),
                event.candidateId(),
                event.aggregateId(),
                json(event.details()),
                timestamp(event.occurredAt())
        );
    }

    private void clearStateTables() {
        List.of(
                "stage_task_results",
                "stage_verdicts",
                "stage_attempts",
                "selection_stage_tasks",
                "processed_commands",
                "votes",
                "voting_sessions",
                "complaints",
                "block_records",
                "candidate_stage_progress",
                "candidates",
                "invitations",
                "selection_stage_rules",
                "selection_regulations"
        ).forEach(table -> jdbcTemplate.update("delete from " + table));
    }

    private void insertRegulation(SelectionRegulation regulation) {
        jdbcTemplate.update(
                """
                insert into selection_regulations (
                    id, name, description, created_at, created_by_user_id, active
                ) values (?, ?, ?, ?, ?, ?)
                """,
                regulation.getId(),
                regulation.getName(),
                regulation.getDescription(),
                timestamp(regulation.getCreatedAt()),
                regulation.getCreatedByUserId(),
                regulation.isActive()
        );
        List<SelectionStage> stages = regulation.getStages();
        for (int index = 0; index < stages.size(); index++) {
            insertStageRule(regulation.getId(), index, stages.get(index));
        }
    }

    private void insertStageRule(String regulationId, int index, SelectionStage stage) {
        jdbcTemplate.update(
                """
                insert into selection_stage_rules (
                    regulation_id, stage_id, stage_order, name, stage_type, attempt_limit, due_days,
                    threshold_percent, criteria, requires_submission
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                regulationId,
                stage.id(),
                index + 1,
                stage.name(),
                stage.type().name(),
                stage.attemptLimit(),
                stage.dueDays(),
                stage.thresholdPercent(),
                stage.criteria(),
                stage.requiresSubmission()
        );
    }

    private void insertInvitation(Invitation invitation) {
        jdbcTemplate.update(
                """
                insert into invitations (
                    id, token, author_user_id, comment, created_at, expires_at,
                    status, activated_by_candidate_id, activated_at
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                invitation.getId(),
                invitation.getToken(),
                invitation.getAuthorUserId(),
                invitation.getComment(),
                timestamp(invitation.getCreatedAt()),
                timestamp(invitation.getExpiresAt()),
                invitation.getStatus().name(),
                invitation.getActivatedByCandidateId(),
                timestamp(invitation.getActivatedAt())
        );
    }

    private void insertCandidate(Candidate candidate) {
        jdbcTemplate.update(
                """
                insert into candidates (
                    id, full_name, candidate_user_id, invitation_id, invited_by_user_id,
                    registered_at, status, current_stage_id, regulation_id
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                candidate.getId(),
                candidate.getFullName(),
                candidate.getCandidateUserId(),
                candidate.getInvitationId(),
                candidate.getInvitedByUserId(),
                timestamp(candidate.getRegisteredAt()),
                candidate.getStatus().name(),
                candidate.getCurrentStageId(),
                candidate.getRegulationId()
        );
        candidate.getStages().forEach(stage -> insertStageProgress(candidate.getId(), stage));
        candidate.getVotingSessions().forEach(session -> insertVotingSession(candidate.getId(), session));
        candidate.getComplaints().forEach(complaint -> insertComplaint(candidate.getId(), complaint));
        candidate.getBlocks().forEach(block -> insertBlock(candidate.getId(), block));
    }

    private void insertStageProgress(String candidateId, StageProgress stage) {
        jdbcTemplate.update(
                """
                insert into candidate_stage_progress (
                    id, candidate_id, stage_id, stage_name, stage_type, attempt_limit, state,
                    attempt_number, submitted_result, submitted_at, verdict, report,
                    decided_by_user_id, decided_at, assigned_interviewer_user_id
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                stage.getId(),
                candidateId,
                stage.getStageId(),
                stage.getStageName(),
                stage.getStageType().name(),
                stage.getAttemptLimit(),
                stage.getState().name(),
                stage.getAttemptNumber(),
                stage.getSubmittedResult(),
                timestamp(stage.getSubmittedAt()),
                stage.getVerdict() != null ? stage.getVerdict().name() : null,
                stage.getReport(),
                stage.getDecidedByUserId(),
                timestamp(stage.getDecidedAt()),
                stage.getAssignedInterviewerUserId()
        );
    }

    private void insertVotingSession(String candidateId, VotingSession session) {
        jdbcTemplate.update(
                """
                insert into voting_sessions (
                    id, candidate_id, stage_id, opened_by_user_id, opened_at, closes_at,
                    threshold_percent, status, accepted, closed_at, closed_by_user_id
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                session.getId(),
                candidateId,
                session.getStageId(),
                session.getOpenedByUserId(),
                timestamp(session.getOpenedAt()),
                timestamp(session.getClosesAt()),
                session.getThresholdPercent(),
                session.getStatus().name(),
                session.getAccepted(),
                timestamp(session.getClosedAt()),
                session.getClosedByUserId()
        );
        session.getVotes().forEach(vote -> insertVote(session.getId(), vote));
    }

    private void insertVote(String votingSessionId, Vote vote) {
        jdbcTemplate.update(
                """
                insert into votes (
                    id, voting_session_id, voter_user_id, choice, reason, created_at
                ) values (?, ?, ?, ?, ?, ?)
                """,
                vote.id(),
                votingSessionId,
                vote.voterUserId(),
                vote.choice().name(),
                vote.reason(),
                timestamp(vote.createdAt())
        );
    }

    private void insertComplaint(String candidateId, Complaint complaint) {
        jdbcTemplate.update(
                """
                insert into complaints (
                    id, candidate_id, actor_user_id, reason, created_at
                ) values (?, ?, ?, ?, ?)
                """,
                complaint.id(),
                candidateId,
                complaint.actorUserId(),
                complaint.reason(),
                timestamp(complaint.createdAt())
        );
    }

    private void insertBlock(String candidateId, BlockRecord block) {
        jdbcTemplate.update(
                """
                insert into block_records (
                    id, candidate_id, actor_user_id, category, reason, created_at, active,
                    resolved_by_user_id, resolution_reason, resolved_at
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                block.getId(),
                candidateId,
                block.getActorUserId(),
                block.getCategory(),
                block.getReason(),
                timestamp(block.getCreatedAt()),
                block.isActive(),
                block.getResolvedByUserId(),
                block.getResolutionReason(),
                timestamp(block.getResolvedAt())
        );
    }

    private String json(Object value) {
        try {
            return objectMapper.writeValueAsString(value);
        } catch (JsonProcessingException exception) {
            throw new IllegalStateException("Could not serialize audit details", exception);
        }
    }

    private Timestamp timestamp(Instant instant) {
        return instant != null ? Timestamp.from(instant) : null;
    }
}
