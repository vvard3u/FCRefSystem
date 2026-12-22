package ru.fcref.system.api;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.Base64;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.request.MockHttpServletRequestBuilder;
import ru.fcref.system.domain.EventRecord;
import ru.fcref.system.domain.EventType;
import ru.fcref.system.domain.Invitation;
import ru.fcref.system.domain.InvitationStatus;
import ru.fcref.system.domain.Role;
import ru.fcref.system.domain.SelectionStage;
import ru.fcref.system.domain.StageType;
import ru.fcref.system.service.SelectionService;
import ru.fcref.system.service.SelectionSnapshot;
import ru.fcref.system.service.SelectionStateRepository;
import ru.fcref.system.service.UserDirectory;

@SpringBootTest(properties = {
        "spring.datasource.url=jdbc:h2:mem:plan;MODE=PostgreSQL;DATABASE_TO_LOWER=TRUE;DB_CLOSE_DELAY=0",
        "spring.datasource.driver-class-name=org.h2.Driver",
        "spring.datasource.username=sa",
        "spring.datasource.password=",
        "spring.sql.init.data-locations=classpath:data-h2.sql",
        "app.member-invitation-quota=2"
})
@AutoConfigureMockMvc(printOnlyOnFailure = false, print = org.springframework.boot.test.autoconfigure.web.servlet.MockMvcPrint.NONE)
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_EACH_TEST_METHOD)
class PlanApplicationTest {

    private static final String ROLES = "/api/users/member-1/roles";
    private static final String INVITES = "/api/invitations";
    private static final String RULES = "/api/regulations";
    private static final String SNAPSHOT = "/api/snapshot";
    private static final String ADMIN = basic("admin", "admin");
    private static final String MEMBER = basic("member", "member");
    private static final String FIRST = basic("privileged", "privileged");
    private static final String SECOND = basic("privileged2", "privileged2");
    private static final Map<String, String> BLOCK = Map.of("category", "review", "reason", "missing");
    private static final Map<String, String> SUPPORT = Map.of("choice", "SUPPORT", "reason", "complete");
    private static final Map<String, String> PASS = Map.of("verdict", "PASSED", "report", "complete");
    private static final Map<String, String> RETRY = Map.of("verdict", "RETRY", "report", "revise");
    private static final SelectionStage TASK = stage("task", 2, 7, 50);

    @Autowired private MockMvc mvc;
    @Autowired private JdbcTemplate jdbc;
    @Autowired private ObjectMapper mapper;
    @Autowired private SelectionController controller;
    @Autowired private SelectionService service;
    @Autowired private UserDirectory users;
    @Autowired private SelectionStateRepository states;

    @Test
    void contextAndSecurityRejectDisabledUserAndAnonymousCommands() throws Exception {
        assertThat(controller).isNotNull();
        assertThat(service.snapshot().users()).hasSize(4);
        mvc.perform(get("/index.html")).andExpect(status().isOk());
        mvc.perform(get("/activate.html")).andExpect(status().isOk());
        mvc.perform(get(SNAPSHOT)).andExpect(status().isUnauthorized());
        assertThat(read(MEMBER, "/api/session").at("/roles/0").asText()).isEqualTo("MEMBER");
        for (String endpoint : List.of(INVITES, RULES, "/api/candidates/c/stage-results",
                "/api/candidates/c/votes", "/api/candidates/c/blocks", ROLES)) {
            send(null, endpoint, Map.of(), 401);
        }
        jdbc.update("update app_users set enabled=false where id='member-1'");
        request(get("/api/session"), MEMBER, 401);
        assertThat(eventCount()).isZero();
    }

    @Test
    void jdbcUserRoleSetSurvivesRepeatedAssignmentAndRevocation() {
        assertThat(users.findById("u")).isEmpty();
        assertThat(users.findByUsername("temp")).isEmpty();
        users.createUser("u", "temp", "example", "Test", Set.of(Role.MEMBER));
        assertThat(users.findByUsername("temp").orElseThrow().getId()).isEqualTo("u");
        assertThat(users.findById("u").orElseThrow().getUsername()).isEqualTo("temp");
        users.assignRole("u", Role.MODERATOR);
        users.assignRole("u", Role.MODERATOR);
        assertThat(count("select count(*) from app_user_roles where user_id='u' and role='MODERATOR'")).isOne();
        users.revokeRole("u", Role.MODERATOR);
        assertThat(users.findById("u").orElseThrow().getRoles()).containsExactly(Role.MEMBER);
    }

    @Test
    void jdbcReplacementIsAtomicAndDoesNotEraseHistory() throws Exception {
        Instant now = Instant.parse("2026-04-04T10:00:00Z");
        Invitation link = new Invitation("link", "token", "member-1", "saved", now, now.plusSeconds(60), InvitationStatus.ACTIVE);
        SelectionSnapshot valid = snapshot(List.of(link));
        states.replaceSnapshot(valid);
        states.replaceSnapshot(valid);
        assertThat(count("select count(*) from invitations")).isOne();
        states.recordEvent(new EventRecord("evt", EventType.INVITATION_CREATED, "member-1", null,
                "link", Map.of("source", "test"), now));
        Invitation other = new Invitation("other", "second", "member-1", "lost", now, now.plusSeconds(60), InvitationStatus.ACTIVE);
        assertThatThrownBy(() -> states.replaceSnapshot(snapshot(List.of(other, other))))
                .isInstanceOf(DataIntegrityViolationException.class);
        assertThat(jdbc.queryForList("select id from invitations", String.class)).containsExactly("link");
        String sql = "select e.details from selection_events e join invitations i on i.id=e.aggregate_id "
                + "where e.id='evt' and e.actor_user_id=i.author_user_id and e.event_type='INVITATION_CREATED'";
        assertThat(mapper.readTree(jdbc.queryForObject(sql, String.class)).path("source").asText()).isEqualTo("test");
    }

    @Test
    void jar01QuotaActivationAndLostResponse() throws Exception {
        JsonNode link = invite("request");
        assertThat(invite("request")).isEqualTo(link);
        assertThat(eventCount()).isOne();
        invite("second");
        rejected(MEMBER, INVITES, Map.of("requestId", "third"), 409, "INVITATION_QUOTA_EXHAUSTED");
        var data = Map.of("token", link.get("token").asText(), "fullName", "Tester");
        rejected(null, INVITES + "/activate", Map.of("token", data.get("token"), "fullName", " "), 400, "VALIDATION_FULLNAME");
        JsonNode result = send(null, INVITES + "/activate", data, 200);
        assertThat(result.at("/candidate/currentStageId").asText()).isEqualTo("form");
        assertThat(result.at("/candidate/stages/0/state").asText()).isEqualTo("AVAILABLE");
        String auth = basic(result.get("username").asText(), result.get("password").asText());
        assertThat(read(auth, "/api/session").get("id")).isEqualTo(result.at("/candidate/candidateUserId"));
        rejected(null, INVITES + "/activate", data, 409, "INVITATION_NOT_ACTIVE");
        assertThat(count("select count(*) from candidates")).isOne();
        assertEvents("INVITATION_ACTIVATED", "CANDIDATE_REGISTERED", "STAGE_ASSIGNED");
    }

    @Test
    void jar02RejectInvalidStageBoundariesAndKeepEarlierAssignment() throws Exception {
        Applicant old = register("initial");
        rejected(ADMIN, RULES, rules(), 400, "REGULATION_EMPTY");
        rejected(ADMIN, RULES, rules(TASK, TASK), 400, "REGULATION_DUPLICATE_STAGE");
        rejected(ADMIN, RULES, rules(stage("a", 0, 7, 50)), 400, "REGULATION_INVALID_ATTEMPT_LIMIT");
        rejected(ADMIN, RULES, rules(stage("a", 1, 0, 50)), 400, "REGULATION_INVALID_DUE_DAYS");
        rejected(ADMIN, RULES, rules(stage("a", 1, 7, 101)), 400, "REGULATION_INVALID_THRESHOLD");
        rejected(ADMIN, RULES, rules(stage("a", 1, 7, 0)), 400, "REGULATION_INVALID_THRESHOLD");
        send(ADMIN, RULES, rules(TASK, stage("last", 1, 1, 100)), 200);
        Applicant fresh = register("next");
        assertThat(card(fresh).get("currentStageId").asText()).isEqualTo("task");
        assertThat(card(old).get("currentStageId").asText()).isEqualTo("form");
        assertThat(card(old).at("/stages/0/assignedInterviewerUserId").asText()).isEqualTo(old.reviewerId());
        assertEvents("REGULATION_CHANGED");
    }

    @Test
    void jar03TwoAttemptsOneSubmissionPerRequestAndNoThirdAttempt() throws Exception {
        send(ADMIN, RULES, rules(TASK), 200);
        Applicant a = register("retry");
        rejected(a.auth(), a.url("stage-results"), Map.of("result", "  "), 400, "VALIDATION_RESULT");
        JsonNode first = submit(a, "version1");
        assertThat(submit(a, "version1")).isEqualTo(first);
        assertEvents("STAGE_RESULT_SUBMITTED");
        assertThat(first.path("attemptNumber").asInt()).isOne();
        rejected(a.reviewer(), a.url("verdicts"), Map.of("verdict", "PASSED", "report", " "), 400, "VALIDATION_REPORT");
        JsonNode second = send(a.reviewer(), a.url("verdicts"), RETRY, 200);
        assertThat(second.get("state").asText()).isEqualTo("RETRY");
        assertThat(second.get("attemptNumber").asInt()).isEqualTo(2);
        assertThat(submit(a, "version2").get("state").asText()).isEqualTo("SUBMITTED");
        assertThat(send(a.reviewer(), a.url("verdicts"), RETRY, 200).get("state").asText()).isEqualTo("FAILED");
        rejected(a.auth(), a.url("stage-results"), Map.of("result", "v3"), 409, "CANDIDATE_STATUS_LOCKED");
        assertThat(card(a).get("status").asText()).isEqualTo("FAILED");
        assertThat(count("select count(*) from selection_events where event_type='STAGE_RESULT_SUBMITTED'")).isEqualTo(2);
    }

    @Test
    void jar04ThresholdEqualityDuplicateVoteComplaintAndEmptySession() throws Exception {
        send(ADMIN, RULES, rules(TASK), 200);
        Applicant a = ready("tie");
        send(ADMIN, a.url("voting"), Map.of(), 200);
        rejected(FIRST, a.url("votes"), Map.of("choice", "SUPPORT", "reason", ""), 400, "VALIDATION_REASON");
        send(FIRST, a.url("votes"), SUPPORT, 200);
        rejected(FIRST, a.url("votes"), SUPPORT, 409, "VOTE_ALREADY_CAST");
        send(SECOND, a.url("votes"), Map.of("choice", "REJECT", "reason", "quality"), 200);
        rejected(SECOND, a.url("complaints"), Map.of("reason", " "), 400, "VALIDATION_REASON");
        send(SECOND, a.url("complaints"), Map.of("reason", "check"), 200);
        assertThat(send(ADMIN, a.url("voting/close"), Map.of(), 200).get("accepted").booleanValue()).isTrue();
        assertThat(card(a).at("/complaints/0/reason").asText()).isEqualTo("check");
        assertThat(card(a).get("status").asText()).isEqualTo("PASSED");
        Applicant b = ready("no votes");
        JsonNode closed = send(ADMIN, b.url("voting/close"), Map.of(), 200);
        assertThat(closed.get("accepted").asText()).isEqualTo("false");
        assertThat(card(b).get("status").asText()).isEqualTo("FAILED");
    }

    @Test
    void jar05OnlyAssignedInterviewerCanBlockAndAdminCanRestoreAndChangeRole() throws Exception {
        Applicant a = register("blocked");
        rejected(a.other(), a.url("blocks"), BLOCK, 403, "ACCESS_DENIED");
        rejected(a.reviewer(), a.url("blocks"), Map.of("reason", "no", "category", ""), 400, "VALIDATION_CATEGORY");
        send(a.reviewer(), a.url("blocks"), BLOCK, 200);
        assertThat(card(a).get("status").asText()).isEqualTo("BLOCKED");
        rejected(a.auth(), a.url("stage-results"), Map.of("result", "x"), 409, "CANDIDATE_STATUS_LOCKED");
        rejected(MEMBER, a.url("unblock"), Map.of("reason", "clear"), 403, "ACCESS_DENIED");
        rejected(ADMIN, a.url("unblock"), Map.of("reason", ""), 400, "VALIDATION_REASON");
        send(ADMIN, a.url("unblock"), Map.of("reason", "clear"), 200);
        assertThat(card(a).at("/blocks/0/active").asText()).isEqualTo("false");
        rejected(MEMBER, RULES, rules(TASK), 403, "ACCESS_DENIED");
        rejected(MEMBER, ROLES, Map.of("role", "ADMIN"), 403, "ACCESS_DENIED");
        send(ADMIN, ROLES, Map.of("role", "PRIVILEGED_MEMBER"), 200);
        send(MEMBER, a.url("complaints"), Map.of("reason", "review"), 200);
        request(delete(ROLES + "/PRIVILEGED_MEMBER"), ADMIN, 200);
        rejected(MEMBER, a.url("complaints"), Map.of("reason", "again"), 403, "ACCESS_DENIED");
        assertThat(read(MEMBER, "/api/session").get("roles").toString()).isEqualTo("[\"MEMBER\"]");
        assertEvents("CANDIDATE_BLOCKED", "CANDIDATE_UNBLOCKED", "ROLE_ASSIGNED", "ROLE_REVOKED");
    }

    @Test
    void rbacChecksOwnerAndInterviewerIndependentlyOfRole() throws Exception {
        Applicant a = register("one");
        Applicant b = register("two");
        assertThat(read(a.auth(), SNAPSHOT).get("candidates").size()).isOne();
        assertThat(read(b.auth(), SNAPSHOT).at("/candidates/0/id").asText()).isEqualTo(b.id());
        rejected(a.auth(), b.url("stage-results"), Map.of("result", "other"), 403, "ACCESS_DENIED");
        submit(a, "one");
        rejected(a.other(), a.url("verdicts"), PASS, 403, "ACCESS_DENIED");
        send(a.reviewer(), a.url("verdicts"), PASS, 200);
        rejected(MEMBER, a.url("votes"), SUPPORT, 403, "ACCESS_DENIED");
        rejected(MEMBER, a.url("complaints"), Map.of("reason", "test"), 403, "ACCESS_DENIED");
        users.createUser("mod", "mod", "fixture", "Moderator", Set.of(Role.MODERATOR));
        String moderator = basic("mod", "fixture");
        rejected(moderator, a.url("votes"), SUPPORT, 403, "ACCESS_DENIED");
        rejected(moderator, ROLES, Map.of("role", "ADMIN"), 403, "ACCESS_DENIED");
        send(FIRST, a.url("votes"), SUPPORT, 200);
        assertThat(card(b).at("/stages/0/state").asText()).isEqualTo("AVAILABLE");
    }

    private SelectionSnapshot snapshot(List<Invitation> links) {
        return new SelectionSnapshot(users.listUsers(), links, List.of(), service.snapshot().regulations(), List.of());
    }

    private JsonNode invite(String key) throws Exception {
        return send(MEMBER, INVITES, Map.of("requestId", key, "comment", "test"), 200);
    }

    private Applicant register(String key) throws Exception {
        String token = invite(key).get("token").asText();
        JsonNode data = send(null, INVITES + "/activate", Map.of("token", token, "fullName", key), 200);
        String reviewer = data.at("/candidate/stages/0/assignedInterviewerUserId").asText();
        assertThat(reviewer).isIn("privileged-1", "privileged-2");
        return new Applicant(data.at("/candidate/id").asText(), reviewer,
                basic(data.get("username").asText(), data.get("password").asText()));
    }

    private Applicant ready(String key) throws Exception {
        Applicant applicant = register(key);
        submit(applicant, key);
        send(applicant.reviewer(), applicant.url("verdicts"), PASS, 200);
        return applicant;
    }

    private JsonNode card(Applicant applicant) throws Exception {
        // Internal details (complaints, blocks) must be inspected as an administrator.
        for (JsonNode candidate : read(ADMIN, SNAPSHOT).get("candidates")) {
            if (candidate.get("id").asText().equals(applicant.id())) {
                return candidate;
            }
        }
        throw new AssertionError("Missing candidate " + applicant.id());
    }

    private JsonNode submit(Applicant applicant, String key) throws Exception {
        return send(applicant.auth(), applicant.url("stage-results"), Map.of("result", key, "requestId", key), 200);
    }

    private static Map<String, Object> rules(SelectionStage... stages) {
        return Map.of("name", "Test", "description", "Plan", "stages", stages);
    }

    private static SelectionStage stage(String id, int limit, int days, int threshold) {
        return new SelectionStage(id, id, StageType.TASK, limit, days, threshold, "result", true);
    }

    private JsonNode read(String auth, String url) throws Exception {
        return request(get(url), auth, 200);
    }

    private JsonNode send(String auth, String url, Object body, int expected) throws Exception {
        return request(post(url).contentType(MediaType.APPLICATION_JSON).content(mapper.writeValueAsBytes(body)), auth, expected);
    }

    private void rejected(String auth, String path, Object body, int statusCode, String code) throws Exception {
        int before = eventCount();
        JsonNode state = read(ADMIN, SNAPSHOT);
        JsonNode error = send(auth, path, body, statusCode);
        assertThat(error.get("code").asText()).isEqualTo(code);
        assertThat(error.get("message").asText()).isNotBlank();
        assertThat(eventCount()).isEqualTo(before);
        assertThat(read(ADMIN, SNAPSHOT)).isEqualTo(state);
    }

    private JsonNode request(MockHttpServletRequestBuilder command, String auth, int code) throws Exception {
        if (auth != null) {
            command.header(HttpHeaders.AUTHORIZATION, auth);
        }
        byte[] response = mvc.perform(command).andExpect(status().is(code)).andReturn().getResponse().getContentAsByteArray();
        return mapper.readTree(response);
    }

    private int count(String sql) {
        return jdbc.queryForObject(sql, Integer.class);
    }

    private int eventCount() {
        return count("select count(*) from selection_events");
    }

    private void assertEvents(String... types) {
        for (String type : types) {
            String sql = "select count(*) from selection_events where event_type=?";
            assertThat(jdbc.queryForObject(sql, Integer.class, type)).as(type).isOne();
        }
    }

    private static String basic(String name, String password) {
        return "Basic " + Base64.getEncoder().encodeToString((name + ":" + password).getBytes(StandardCharsets.UTF_8));
    }

    private record Applicant(String id, String reviewerId, String auth) {
        String url(String operation) {
            return "/api/candidates/" + id + "/" + operation;
        }

        String reviewer() {
            return reviewerId.equals("privileged-1") ? FIRST : SECOND;
        }

        String other() {
            return reviewerId.equals("privileged-1") ? SECOND : FIRST;
        }
    }
}
