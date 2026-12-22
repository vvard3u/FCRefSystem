"""Additional checks of the running JAR against SAD and the test plan."""

import unittest
import uuid

import psycopg
from playwright.sync_api import expect, sync_playwright

from harness import ADMIN, BLOCK, MEMBER, REVIEWERS, SUPPORT, VOTER, application
from test_browser import login, open_view, profile


class ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = cls.enterClassContext(application())

    def test_api_error_for_invalid_fields(self):
        app = self.app
        before = app.get()
        for path, auth, body, code in [
            ("/regulations", ADMIN, {"name": "Bad", "stages": "wrong type"}, "BAD_REQUEST"),
            ("/users/member-1/roles", ADMIN, {"role": "UNKNOWN"}, "BAD_REQUEST"),
            ("/invitations/activate", None, {"fullName": "Test"}, "VALIDATION_TOKEN"),
            ("/invitations/activate", None, {"fullName": "Test", "token": " "}, "VALIDATION_TOKEN"),
        ]:
            with self.subTest(path=path, body=body):
                error = app.post(path, auth, body, expected=400)
                self.assertEqual(error["code"], code)
                self.assertTrue(error["message"].strip())
                self.assertEqual(app.get(), before)

    def test_cancel_link_and_withdraw_only_own_vote(self):
        app = self.app
        link = app.post("/invitations", MEMBER, {"comment": "cancel", "requestId": uuid.uuid4().hex})
        path = f"/invitations/{link['id']}/cancel"
        app.post(path, VOTER, expected=403)
        self.assertEqual(app.post(path, MEMBER)["status"], "CANCELLED")
        app.post(path, MEMBER, expected=409)
        app.post("/invitations/activate", None, {"token": link["token"], "fullName": "Test"}, expected=409)

        person = app.ready()
        vote = app.post(person.path("votes"), VOTER, SUPPORT)
        path = person.path(f"votes/{vote['id']}/withdraw")
        app.post(path, REVIEWERS["privileged-2"], expected=404)
        self.assertEqual(app.post(path, VOTER), vote)
        app.stop()
        app.start()
        self.assertEqual(app.one("select status from invitations where id=%s", link["id"]), ("CANCELLED",))
        self.assertEqual(app.one("select count(*) from votes where id=%s", vote["id"]), (0,))
        self.assertEqual(app.one("select count(*) from selection_events where event_type='VOTE_WITHDRAWN' "
                                 "and candidate_id=%s", person.id), (1,))
        new_vote = app.post(person.path("votes"), VOTER, SUPPORT)
        self.assertNotEqual(new_vote["id"], vote["id"])
        app.post(path, VOTER, expected=404)
        app.post(person.path("voting/close"), ADMIN)
        app.post(person.path(f"votes/{new_vote['id']}/withdraw"), VOTER, expected=409)
        self.assertEqual(app.one("select choice from votes where id=%s", new_vote["id"]), ("SUPPORT",))

    def test_disabled_account_cannot_log_in(self):
        app = self.app
        app.db.execute("insert into app_users values ('off','off','{noop}fixture','Test',false)")
        app.post("/session", ("off", "fixture"), expected=401)
        self.assertEqual(app.rows("select user_id from user_sessions where user_id='off'"), [])

    def test_rbac02_moderator_can_manage_tasks_but_not_vote_or_grant_roles(self):
        app = self.app
        person = app.ready()
        path = f"/users/{person.user_id}/roles"
        app.post(path, ADMIN, {"role": "MODERATOR"})
        tasks = app.get("/tasks", person.auth)
        payload = {"name": "Analysis", "description": "Explain the solution", "stageId": "task"}
        task = app.post("/tasks", person.auth, payload)
        self.assertIn(task, app.get("/tasks", person.auth))
        app.post("/tasks/" + task["id"] + "/archive", person.auth)
        self.assertEqual(app.get("/tasks", person.auth), tasks)
        before = app.get()
        app.post(person.path("votes"), person.auth, SUPPORT, expected=403)
        app.post(path, person.auth, {"role": "ADMIN"}, expected=403)
        self.assertEqual(app.get(), before)
        app.exchange(path + "/MODERATOR", ADMIN, method="DELETE")
        app.get("/tasks", person.auth, expected=403)
        app.post("/tasks", person.auth, payload, expected=403)

    def test_rbac03_assignment_is_required_unless_admin(self):
        app = self.app
        p = app.register()
        app.post(p.path("stage-results"), ADMIN, {"result": "not mine", "requestId": "admin"}, expected=403)
        app.submit(p, "review")
        other = next(auth for uid, auth in REVIEWERS.items() if uid != p.reviewer_id)
        before = app.get()
        verdict = {"verdict": "PASSED", "report": "complete"}
        app.post(p.path("verdicts"), other, verdict, expected=403)
        app.post(p.path("blocks"), other, BLOCK, expected=403)
        self.assertEqual(app.get(), before)
        app.post(p.path("blocks"), p.reviewer, BLOCK)
        app.post(p.path("unblock"), p.reviewer, {"reason": "resolved"}, expected=403)
        app.post(p.path("unblock"), ADMIN, {"reason": "resolved"})
        result = app.post(p.path("verdicts"), ADMIN, verdict)
        self.assertEqual(result["decidedByUserId"], "admin-1")

    def test_rec03_replay_after_retry_returns_the_original_submission(self):
        app = self.enterContext(application())
        app.rules("task")
        person = app.register()
        first = app.submit(person, "original")
        app.judge(person, "RETRY")
        second = app.submit(person, "revision")
        self.assertEqual(second["attemptNumber"], 2)
        app.stop()
        app.start()
        before = app.get()
        self.assertEqual(app.submit(person, "original"), first)
        self.assertEqual(app.get(), before)
        self.assertEqual(app.card(person)["stages"][0]["submittedResult"], "revision")

    def test_db05_delivery_rejects_duplicate_attempt_and_verdict(self):
        app = self.app
        person = app.ready()
        query = """
            select a.id, a.progress_id, v.id from stage_attempts a
            join stage_verdicts v on v.attempt_id=a.id
            join candidate_stage_progress p on p.id=a.progress_id where p.candidate_id=%s
        """
        attempt, progress, verdict = app.one(query, person.id)
        with app.db.transaction(force_rollback=True):
            for statement, key in [
                ("""insert into stage_attempts (id,progress_id,attempt_number,started_at,due_at)
                    select %s,progress_id,attempt_number,started_at,due_at from stage_attempts where id=%s""", attempt),
                ("""insert into stage_verdicts (id,attempt_id,verdict,report,decided_by_user_id,decided_at)
                    select %s,attempt_id,verdict,report,decided_by_user_id,decided_at from stage_verdicts where id=%s""", verdict),
            ]:
                with self.assertRaises(psycopg.errors.UniqueViolation) as failure:
                    with app.db.transaction():
                        app.db.execute(statement, (uuid.uuid4().hex, key))
                self.assertEqual(failure.exception.sqlstate, "23505")
                self.assertEqual(app.rows(query, person.id), [(attempt, progress, verdict)])

    def test_rec03_same_key_with_changed_payload_is_rejected(self):
        app = self.app
        key = uuid.uuid4().hex
        link = app.post("/invitations", MEMBER, {"requestId": key, "comment": "first"})
        before = app.get()
        error = app.post("/invitations", MEMBER, {"requestId": key, "comment": "second"}, expected=409)
        self.assertEqual(error["code"], "REQUEST_CONFLICT")
        self.assertEqual(app.get(), before)
        self.assertEqual(app.one("select comment from invitations where id=%s", link["id"]), ("first",))

    def test_rec04_vote_and_session_survive_restart(self):
        app = self.app
        person = app.ready()
        vote = app.post(person.path("votes"), VOTER, SUPPORT)
        second = app.post(person.path("votes"), REVIEWERS["privileged-2"], {"choice": "REJECT", "reason": "retry"})
        token = app.post("/session", ADMIN)["token"]
        before = app.get(auth=None, token=token)
        app.stop()
        app.start()
        self.assertEqual(app.get(auth=None, token=token), before)
        self.assertEqual(app.card(person)["votingSessions"][0]["votes"], [vote, second])

    def test_ui03_counts_only_own_active_invitations(self):
        app = self.enterContext(application())
        app.post("/invitations", MEMBER, {"comment": "valid"})
        old = app.post("/invitations", MEMBER, {"comment": "expired"})
        app.stop()
        app.db.execute("""update invitations set created_at=now()-interval '31 days',
                          expires_at=now()-interval '1 day' where id=%s""", (old["id"],))
        app.start()

        pw = self.enterContext(sync_playwright())
        browser = pw.chromium.launch()
        self.addCleanup(browser.close)
        for auth, counts in [(MEMBER, ["2", "1", "2"]), (ADMIN, ["3", "0", "0"])]:
            with self.subTest(user=auth[0]), profile(browser) as page:
                login(page, app, auth)
                open_view(page, "invitations")
                expect(page.locator("#app .status-item strong")).to_have_text(counts)
                if auth == MEMBER:
                    expect(page.locator("#app table")).to_contain_text("Истекло")


if __name__ == "__main__":
    unittest.main(verbosity=2)
