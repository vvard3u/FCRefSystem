package ru.fcref.system.service;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.springframework.jdbc.core.JdbcTemplate;
import ru.fcref.system.domain.BlockRecord;
import ru.fcref.system.domain.Candidate;
import ru.fcref.system.domain.CandidateStatus;
import ru.fcref.system.domain.Complaint;
import ru.fcref.system.domain.EventRecord;
import ru.fcref.system.domain.EventType;
import ru.fcref.system.domain.Invitation;
import ru.fcref.system.domain.InvitationStatus;
import ru.fcref.system.domain.SelectionRegulation;
import ru.fcref.system.domain.SelectionStage;
import ru.fcref.system.domain.StageProgress;
import ru.fcref.system.domain.StageState;
import ru.fcref.system.domain.StageType;
import ru.fcref.system.domain.StageTask;
import ru.fcref.system.domain.Verdict;
import ru.fcref.system.domain.Vote;
import ru.fcref.system.domain.VoteChoice;
import ru.fcref.system.domain.VotingSession;

/** Used at startup and after a failed transaction. Users are always read from UserDirectory. */
final class JdbcSelectionReader {
    private final JdbcTemplate db;
    private final ObjectMapper json;

    JdbcSelectionReader(JdbcTemplate db, ObjectMapper json) {
        this.db = db;
        this.json = json;
    }

    SelectionSnapshot load() {
        List<SelectionRegulation> rules = regulations();
        List<Invitation> links = db.query("select * from invitations order by created_at,id", (rs, i) -> {
            Invitation link = new Invitation(rs.getString("id"), rs.getString("token"), rs.getString("author_user_id"),
                    rs.getString("comment"), time(rs, "created_at"), time(rs, "expires_at"),
                    InvitationStatus.valueOf(rs.getString("status")));
            if (link.getStatus() == InvitationStatus.ACTIVATED) {
                link.activate(rs.getString("activated_by_candidate_id"), time(rs, "activated_at"));
            }
            return link;
        });
        Map<String, Candidate> cards = new LinkedHashMap<>();
        db.query("select * from candidates order by registered_at,id", rs -> {
            Candidate c = new Candidate(rs.getString("id"), rs.getString("full_name"), rs.getString("candidate_user_id"),
                    rs.getString("invitation_id"), rs.getString("invited_by_user_id"), time(rs, "registered_at"),
                    CandidateStatus.valueOf(rs.getString("status")), rs.getString("current_stage_id"));
            c.bindRegulation(rs.getString("regulation_id"));
            if (rs.getString("status_before_block") != null) {
                c.suspend(CandidateStatus.valueOf(rs.getString("status_before_block")));
            }
            cards.put(c.getId(), c);
        });
        Map<String, List<StageTask>> assigned = new LinkedHashMap<>();
        db.query("""
                select p.id,t.id,t.stage_id,t.name,t.description from candidate_stage_progress p
                join candidates c on c.id=p.candidate_id
                join selection_stage_tasks t on t.regulation_id=c.regulation_id and t.stage_id=p.stage_id
                where t.created_at <= p.assigned_at and (t.archived_at is null or t.archived_at > p.assigned_at)
                order by t.task_order
                """, rs -> {
                    StageTask task = new StageTask(rs.getString(2), rs.getString(3), rs.getString(4), rs.getString(5));
                    assigned.computeIfAbsent(rs.getString(1), k -> new ArrayList<>()).add(task);
                });
        db.query("""
                select p.*, a.due_at from candidate_stage_progress p
                left join stage_attempts a on a.progress_id=p.id and a.attempt_number=p.attempt_number
                order by length(p.id),p.id
                """, rs -> {
            StageProgress stage = new StageProgress(rs.getString("id"), rs.getString("stage_id"), rs.getString("stage_name"),
                    StageType.valueOf(rs.getString("stage_type")), rs.getInt("attempt_limit"),
                    StageState.valueOf(rs.getString("state")), rs.getInt("attempt_number"));
            stage.assignTasks(assigned.getOrDefault(stage.getId(), List.of()));
            stage.setDueAt(time(rs, "due_at"));
            stage.assignInterviewer(rs.getString("assigned_interviewer_user_id"));
            if (rs.getString("submitted_result") != null) {
                stage.submit(rs.getString("submitted_result"), time(rs, "submitted_at"));
                stage.setState(StageState.valueOf(rs.getString("state")));
            }
            if (rs.getString("verdict") != null) {
                stage.decide(Verdict.valueOf(rs.getString("verdict")), rs.getString("report"),
                        rs.getString("decided_by_user_id"), time(rs, "decided_at"));
            }
            cards.get(rs.getString("candidate_id")).getStages().add(stage);
        });
        loadVotes(cards);
        loadReviews(cards);
        List<EventRecord> events = db.query("select * from selection_events order by event_order", (rs, i) ->
                new EventRecord(rs.getString("id"), EventType.valueOf(rs.getString("event_type")), rs.getString("actor_user_id"),
                        rs.getString("candidate_id"), rs.getString("aggregate_id"), details(rs.getString("details")),
                        time(rs, "occurred_at")));
        return new SelectionSnapshot(List.of(), links, List.copyOf(cards.values()), rules, events);
    }

    private List<SelectionRegulation> regulations() {
        Map<String, List<SelectionStage>> rules = new LinkedHashMap<>();
        db.query("select * from selection_stage_rules order by regulation_id,stage_order", rs -> {
            SelectionStage stage = new SelectionStage(rs.getString("stage_id"), rs.getString("name"),
                    StageType.valueOf(rs.getString("stage_type")), rs.getInt("attempt_limit"), rs.getInt("due_days"),
                    rs.getObject("threshold_percent", Integer.class), rs.getString("criteria"), rs.getBoolean("requires_submission"));
            rules.computeIfAbsent(rs.getString("regulation_id"), id -> new ArrayList<>()).add(stage);
        });
        return db.query("select * from selection_regulations order by created_at,length(id),id", (rs, i) ->
                new SelectionRegulation(rs.getString("id"), rs.getString("name"), rs.getString("description"),
                        time(rs, "created_at"), rs.getString("created_by_user_id"),
                        rules.getOrDefault(rs.getString("id"), List.of()), rs.getBoolean("active")));
    }

    private void loadVotes(Map<String, Candidate> cards) {
        Map<String, VotingSession> sessions = new LinkedHashMap<>();
        db.query("select * from voting_sessions order by opened_at,length(id),id", rs -> {
            VotingSession session = new VotingSession(rs.getString("id"), rs.getString("stage_id"),
                    rs.getString("opened_by_user_id"), time(rs, "opened_at"), time(rs, "closes_at"), rs.getInt("threshold_percent"));
            if ("CLOSED".equals(rs.getString("status"))) {
                session.close(rs.getBoolean("accepted"), rs.getString("closed_by_user_id"), time(rs, "closed_at"));
            }
            cards.get(rs.getString("candidate_id")).getVotingSessions().add(session);
            sessions.put(session.getId(), session);
        });
        db.query("select * from votes order by created_at,length(id),id", rs -> {
            sessions.get(rs.getString("voting_session_id")).addVote(new Vote(rs.getString("id"), rs.getString("voter_user_id"),
                    VoteChoice.valueOf(rs.getString("choice")), rs.getString("reason"), time(rs, "created_at")));
        });
    }

    private void loadReviews(Map<String, Candidate> cards) {
        db.query("select * from complaints order by created_at,length(id),id", rs -> {
            cards.get(rs.getString("candidate_id")).getComplaints().add(new Complaint(rs.getString("id"),
                    rs.getString("actor_user_id"), rs.getString("reason"), time(rs, "created_at")));
        });
        db.query("select * from block_records order by created_at,length(id),id", rs -> {
            BlockRecord block = new BlockRecord(rs.getString("id"), rs.getString("actor_user_id"),
                    rs.getString("category"), rs.getString("reason"), time(rs, "created_at"));
            if (!rs.getBoolean("active")) {
                block.resolve(rs.getString("resolved_by_user_id"), rs.getString("resolution_reason"), time(rs, "resolved_at"));
            }
            cards.get(rs.getString("candidate_id")).getBlocks().add(block);
        });
    }

    private static Instant time(ResultSet row, String name) throws SQLException {
        Timestamp value = row.getTimestamp(name);
        return value == null ? null : value.toInstant();
    }

    private Map<String, Object> details(String value) {
        try {
            return json.readValue(value, new TypeReference<>() { });
        } catch (JsonProcessingException e) {
            throw new IllegalStateException("Invalid selection event details", e);
        }
    }
}
