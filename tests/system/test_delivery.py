"""PG, REC, E2E and RBAC against the JAR and the PostgreSQL schema it actually supplies."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import tempfile
from threading import Barrier
import unittest
import uuid

import psycopg

from harness import ADMIN, BLOCK, HOST, MEMBER, PORT, SUPPORT, VOTER, application, connect, database


def instant(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class LiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = cls.enterClassContext(application())

    def setUp(self):
        # Unique IDs per scenario. Two stages keep the issuer's roles unchanged on a pass.
        self.regulation = self.app.rules("first", "second")

    def test_session_token_revocation_and_lifetime(self):
        app = self.app
        for reason in ("idle", "absolute", "logout"):
            with self.subTest(reason=reason):
                token = app.post("/session", MEMBER)["token"]
                self.assertEqual(app.get("/session", None, token=token)["id"], "member-1")
                key = sha256(token.encode()).digest()
                self.assertEqual(app.one("select user_id from user_sessions where id_hash=%s", key), ("member-1",))
                if reason == "idle":
                    app.db.execute("update user_sessions set created_at=now()-interval '10 days', "
                                   "last_activity_at=now()-interval '7 days' where id_hash=%s", (key,))
                elif reason == "absolute":
                    app.db.execute("update user_sessions set created_at=now()-interval '30 days' where id_hash=%s", (key,))
                else:
                    app.exchange("/session", None, method="DELETE", token=token)
                    self.assertTrue(app.one("select revoked_at is not null from user_sessions where id_hash=%s", key)[0])
                app.get("/snapshot", None, token=token, expected=401)

    def test_catalog_archiving_preserves_assignment_and_answers(self):
        app = self.app
        payload = {"name": "Analysis", "description": "Explain the solution", "stageId": "first"}
        app.post("/tasks", MEMBER, payload, expected=403)
        task = app.post("/tasks", ADMIN, payload)
        p = app.register()
        path = "/tasks/" + task["id"] + "/archive"
        app.post(path, MEMBER, expected=403)
        app.post(path, ADMIN)
        self.assertEqual(app.get("/tasks"), [])
        self.assertEqual(app.card(p, p.auth)["stages"][0]["tasks"], [task])
        self.assertEqual(app.card(app.register())["stages"][0]["tasks"], [])
        app.submit(p, "missing", expected=400)
        body = {"requestId": "attempt", "taskResults": {task["id"]: "solution"}}
        app.post(p.path("stage-results"), p.auth, body)
        app.post(p.path("stage-results"), p.auth, body)
        self.assertEqual(app.rows("select r.result from stage_task_results r "
                                  "join stage_attempts a on a.id=r.attempt_id "
                                  "join candidate_stage_progress s on s.id=a.progress_id "
                                  "where s.candidate_id=%s and r.task_id=%s", p.id, task["id"]), [("solution",)])

    def test_db04_delivery_rejects_duplicate_vote_even_outside_service(self):
        app = self.app
        p = app.ready()
        vote = app.post(p.path("votes"), VOTER, SUPPORT)
        with app.db.transaction(force_rollback=True):
            with self.assertRaises(psycopg.errors.UniqueViolation, msg="DB-04: database accepted two votes") as error:
                with app.db.transaction():
                    app.db.execute("""
                        insert into votes (id,voting_session_id,voter_user_id,choice,reason,created_at)
                        select 'other-id',voting_session_id,voter_user_id,'REJECT','changed',now() from votes where id=%s
                    """, (vote["id"],))
            self.assertEqual(error.exception.sqlstate, "23505")
            self.assertEqual(app.one("select count(*) from votes where id=%s", vote["id"]), (1,))

    def test_pg01_link_account_stage_and_duplicate_activation(self):
        app = self.app
        p = app.register()
        query = """
            select c.id, u.username, i.author_user_id, s.stage_id, s.assigned_interviewer_user_id
            from candidates c join invitations i on c.invitation_id=i.id
            join app_users u on u.id=c.candidate_user_id
            join candidate_stage_progress s on s.candidate_id=c.id and s.stage_id=c.current_stage_id
            where i.id=%s
        """
        self.assertEqual(app.rows(query, p.invitation_id), [(p.id, p.auth[0], "member-1", "first", p.reviewer_id)])
        link = next(i for i in app.get(auth=MEMBER)["invitations"] if i["id"] == p.invitation_id)
        refusal = app.post("/invitations/activate", None, {"token": link["token"], "fullName": "Again"}, expected=409)
        self.assertEqual(refusal["code"], "INVITATION_NOT_ACTIVE")
        self.assertEqual(app.one("select count(*) from candidates where invitation_id=%s", p.invitation_id), (1,))

    def test_pg02_regulation_version(self):
        app = self.app
        p = app.register()
        new = app.rules("changed")
        self.assertEqual(app.rows("select id from selection_regulations where active"), [(new["id"],)])
        self.assertEqual(app.rows("select stage_order,stage_id from selection_stage_rules "
                                  "where regulation_id=%s order by stage_order", self.regulation["id"]),
                         [(1, "first"), (2, "second")])
        self.assertEqual(app.card(p)["currentStageId"], "first")
        self.assertTrue(app.rows("select 1 from information_schema.columns where table_schema=current_schema() "
                                 "and table_name='candidates' and column_name='regulation_id'"),
                        "PG-02: candidates.regulation_id is missing")
        self.assertEqual(app.one("select regulation_id from candidates where id=%s", p.id), (self.regulation["id"],))

    def test_jar02_earlier_assignment_is_still_usable(self):
        app = self.app
        p = app.register()
        app.rules("changed")
        self.assertEqual(app.submit(p, "old-stage")["state"], "SUBMITTED")

    def test_pg03_attempts_and_verdict(self):
        app = self.app
        p = app.register()
        progress = app.submit(p, "original")
        decision = app.judge(p, "RETRY", "revise")
        self.assertEqual(app.submit(p, "revision")["attemptNumber"], 2)
        for name in ("stage_attempts", "stage_verdicts"):
            self.assertIsNotNone(app.one("select to_regclass(%s)", name)[0], f"PG-03: missing {name}")
        rows = app.rows("""
            select a.attempt_number, a.submitted_result, v.verdict, v.report, v.decided_by_user_id, v.decided_at
            from stage_attempts a left join stage_verdicts v on v.attempt_id=a.id
            where a.progress_id=%s order by a.attempt_number
        """, progress["id"])
        self.assertEqual(rows, [(1, "original", "RETRY", "revise", p.reviewer_id, instant(decision["decidedAt"])),
                                (2, "revision", None, None, None, None)])

    def test_pg04_result_complaint_and_unique_vote(self):
        app = self.app
        p = app.ready()
        app.post(p.path("votes"), VOTER, SUPPORT)
        self.assertEqual(app.post(p.path("votes"), VOTER, SUPPORT, expected=409)["code"], "VOTE_ALREADY_CAST")
        app.post(p.path("complaints"), VOTER, {"reason": "clarify"})
        closed = app.post(p.path("voting/close"), ADMIN)
        self.assertTrue(closed["accepted"])
        self.assertEqual(app.rows("select voter_user_id, choice from votes where voting_session_id=%s", closed["id"]),
                         [("privileged-1", "SUPPORT")])
        self.assertEqual(app.one("select accepted,closed_at from voting_sessions where id=%s", closed["id"]),
                         (True, instant(closed["closedAt"])))
        self.assertEqual(app.rows("select reason,actor_user_id from complaints where candidate_id=%s", p.id),
                         [("clarify", "privileged-1")])

    def test_pg05_block_role_and_audit(self):
        app = self.app
        p = app.register()
        block = app.post(p.path("blocks"), p.reviewer, BLOCK)
        app.post(p.path("unblock"), ADMIN, {"reason": "resolved"})
        path = f"/users/{p.user_id}/roles"
        app.post(path, ADMIN, {"role": "MODERATOR"})
        self.assertEqual(app.one("select count(*) from app_user_roles where user_id=%s and role='MODERATOR'", p.user_id), (1,))
        app.exchange(path + "/MODERATOR", ADMIN, method="DELETE")
        self.assertEqual(app.one("select active, reason, resolution_reason from block_records where id=%s and candidate_id=%s",
                                 block["id"], p.id), (False, BLOCK["reason"], "resolved"))
        self.assertFalse(app.rows("select 1 from app_user_roles where user_id=%s and role='MODERATOR'", p.user_id))
        self.assertCountEqual(app.rows("select event_type,actor_user_id from selection_events where aggregate_id in (%s,%s)",
                                       block["id"], p.user_id),
                              [("CANDIDATE_BLOCKED", p.reviewer_id), ("CANDIDATE_UNBLOCKED", "admin-1"),
                               ("ROLE_ASSIGNED", "admin-1"), ("ROLE_REVOKED", "admin-1")])

    def test_e2e01_to_05_success_retry_rejection_and_history(self):
        app = self.app
        a, b = app.register(), app.register()
        self.assertEqual(app.card(a, a.auth)["currentStageId"], "first")
        self.assertEqual(app.submit(a, "original")["state"], "SUBMITTED")
        self.assertEqual(app.judge(a, "RETRY")["attemptNumber"], 2)
        self.assertEqual(app.card(a, a.reviewer)["stages"][0]["submittedResult"], "original")
        app.submit(a, "revision")
        app.judge(a, "PASSED")
        app.post(a.path("votes"), VOTER, SUPPORT)
        self.assertTrue(app.post(a.path("voting/close"), ADMIN)["accepted"])
        self.assertEqual(app.card(a)["currentStageId"], "second")
        app.submit(b, "insufficient")
        self.assertEqual(app.judge(b, "FAILED", "incomplete")["state"], "FAILED")
        self.assertEqual(app.submit(b, "again", expected=409)["code"], "CANDIDATE_STATUS_LOCKED")
        self.assertEqual(len(app.card(b)["stages"]), 1)
        events = app.get()["events"]
        expected = Counter(INVITATION_ACTIVATED=1, CANDIDATE_REGISTERED=1, STAGE_ASSIGNED=2, STAGE_RESULT_SUBMITTED=2,
                           VERDICT_RECORDED=2, VOTE_OPENED=1, VOTE_CAST=1, VOTE_CLOSED=1)
        self.assertEqual(Counter(e["type"] for e in events if e["candidateId"] == a.id), expected)
        for user in (a, b):
            self.assertEqual([c["id"] for c in app.get(auth=user.auth)["candidates"]], [user.id])

    def test_rbac01_protect_internal_data_even_in_nested_fields(self):
        app = self.app
        p = app.ready()
        app.post(p.path("votes"), VOTER, {"choice": "REJECT", "reason": "internal-vote"})
        app.post(p.path("complaints"), VOTER, {"reason": "internal-complaint"})
        app.post(p.path("blocks"), p.reviewer, {"category": "review", "reason": "internal-block"})
        doc = app.get(auth=p.auth)
        self.assertEqual([c["id"] for c in doc["candidates"]], [p.id])
        markers = ("internal-vote", "internal-complaint", "internal-block", "evidence")
        exposed = [marker for marker in markers if marker in str(doc)]
        self.assertEqual(exposed, [], "RBAC-01: internal fields in the candidate API response")

    def test_jar04_vote_requires_choice(self):
        p = self.app.ready()
        self.app.post(p.path("votes"), VOTER, {"reason": "complete"}, expected=400)

    def test_jar03_decision_requires_verdict(self):
        p = self.app.register()
        self.app.submit(p, "first")
        self.app.post(p.path("verdicts"), p.reviewer, {"report": "complete"}, expected=400)

    def test_jar05_grant_requires_role(self):
        self.app.post("/users/member-1/roles", ADMIN, {}, expected=400)

    def test_rbac05_session_contract(self):
        app = self.app
        app.get(auth=None, expected=401)
        self.assertIsNotNone(app.one("select to_regclass('user_sessions')")[0],
                             "RBAC-05: user_sessions is missing from the application database.")

    def test_rec01_rollback_observed_from_new_connection(self):
        app = self.app
        p = app.register()
        query = "select status,(select count(*) from selection_events) from candidates where id=%s"
        before = app.one(query, p.id)
        with self.assertRaises(psycopg.errors.NotNullViolation):
            with app.db.transaction():
                app.db.execute("update candidates set status='BLOCKED' where id=%s", (p.id,))
                app.db.execute("insert into selection_events(id,event_type,details,occurred_at) values ('bad',null,'{}',now())")
        with connect(app.db.info.dbname) as reader:
            self.assertEqual(reader.execute(query, (p.id,)).fetchone(), before)

    def test_rec03_idempotent_repeat_after_lost_response(self):
        app = self.app
        command = dict(comment="repeat", requestId=uuid.uuid4().hex)
        app.post("/invitations", MEMBER, command)  # Client discarded the successful response.
        issued = app.one("select id from invitations where comment='repeat'")[0]
        retry = app.post("/invitations", MEMBER, command)
        self.assertEqual(retry["id"], issued)
        self.assertEqual(app.rows("select id from invitations where comment='repeat'"), [(issued,)])
        self.assertEqual(app.rows("select event_type from selection_events where aggregate_id=%s", issued),
                         [("INVITATION_CREATED",)])

    def test_rec03_concurrent_submission_produces_one_event(self):
        app = self.app
        p = app.register()
        start = Barrier(2, timeout=10)

        def submit():
            start.wait()
            return app.submit(p, "simultaneous")

        with ThreadPoolExecutor(max_workers=2) as threads:
            requests = [threads.submit(submit) for _ in range(2)]
            replies = [request.result(timeout=30) for request in requests]
        self.assertEqual(replies[0], replies[1])
        self.assertEqual(replies[0]["state"], "SUBMITTED")
        self.assertEqual(app.one("select count(*) from selection_events "
                                 "where candidate_id=%s and event_type='STAGE_RESULT_SUBMITTED'", p.id), (1,))


class RecoveryTests(unittest.TestCase):
    def test_rec02_failure_does_not_change_memory_or_database(self):
        with application() as app:
            p = app.register()
            before = app.card(p)
            events = app.one("select count(*) from selection_events")
            app.db.execute("alter table selection_events add constraint tp_reject "
                           "check(event_type <> 'CANDIDATE_BLOCKED') not valid")
            try:
                app.post(p.path("blocks"), p.reviewer, BLOCK, expected=500)
            finally:
                app.db.execute("alter table selection_events drop constraint tp_reject")
            self.assertEqual(app.one("select status from candidates where id=%s", p.id), (before["status"],))
            self.assertEqual(app.one("select count(*) from selection_events"), events)
            self.assertEqual(app.card(p)["status"], before["status"], "REC-02: in-memory status after rejected write")
            self.assertEqual(app.card(p), before)
            self.assertEqual(len(app.get()["events"]), events[0])

    def test_rec04_restart_preserves_accepted_results(self):
        with application() as app:
            p = app.ready()
            before = app.card(p)
            events = app.get()["events"]
            app.stop()
            app.start()
            state = app.get()
            self.assertIn(p.id, [c["id"] for c in state["candidates"]], "REC-04: candidate lost after restart")
            self.assertEqual(app.card(p), before)
            self.assertCountEqual(state["events"], events)

    @unittest.skipUnless(shutil.which("pg_dump") and shutil.which("pg_restore"), "PostgreSQL client tools required")
    def test_rec05_restore_to_empty_database(self):
        queries = [
            "select c.id,i.id,s.stage_id,s.submitted_result,s.verdict from candidates c "
            "join invitations i on c.invitation_id=i.id join candidate_stage_progress s on s.candidate_id=c.id",
            "select s.id,v.id,v.voter_user_id from voting_sessions s join votes v on s.id=v.voting_session_id",
            "select id,event_type,candidate_id,aggregate_id from selection_events order by id",
        ]
        with application() as app, database() as restored, tempfile.TemporaryDirectory() as folder:
            p = app.ready()
            app.post(p.path("votes"), VOTER, SUPPORT)
            before = [app.rows(q) for q in queries]
            self.assertTrue(all(before))
            archive = str(Path(folder) / "fixture.dump")
            options = ["-h", HOST, "-p", str(PORT), "-U", app.db.info.user]
            subprocess.run(["pg_dump", *options, "-Fc", "-f", archive, app.db.info.dbname], check=True)
            subprocess.run(["pg_restore", *options, "--exit-on-error", "--no-owner", "-d", restored.info.dbname, archive],
                           check=True)
            self.assertEqual([restored.execute(q).fetchall() for q in queries], before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
