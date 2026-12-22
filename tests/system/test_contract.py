"""Additional checks of the running JAR against SAD and the test plan."""

import unittest
import uuid

import psycopg
from playwright.sync_api import expect, sync_playwright

from harness import ADMIN, MEMBER, SUPPORT, VOTER, application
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

    def test_disabled_account_cannot_log_in(self):
        app = self.app
        app.db.execute("insert into app_users values ('off','off','{noop}fixture','Test',false)")
        app.post("/session", ("off", "fixture"), expected=401)
        self.assertEqual(app.rows("select user_id from user_sessions where user_id='off'"), [])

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
        token = app.post("/session", ADMIN)["token"]
        before = app.get(auth=None, token=token)
        app.stop()
        app.start()
        self.assertEqual(app.get(auth=None, token=token), before)
        self.assertEqual(app.card(person)["votingSessions"][0]["votes"], [vote])

    def test_ui03_counts_only_own_active_invitations(self):
        with application() as app, sync_playwright() as pw:
            app.post("/invitations", MEMBER, {"comment": "valid"})
            old = app.post("/invitations", MEMBER, {"comment": "expired"})
            app.stop()
            app.db.execute("""update invitations set created_at=now()-interval '31 days',
                              expires_at=now()-interval '1 day' where id=%s""", (old["id"],))
            app.start()
            browser = pw.chromium.launch()
            try:
                for auth, counts in [(MEMBER, ["2", "1", "2"]), (ADMIN, ["3", "0", "0"])]:
                    with self.subTest(user=auth[0]), profile(browser) as page:
                        login(page, app, auth)
                        open_view(page, "invitations")
                        expect(page.locator("#app .status-item strong")).to_have_text(counts)
                        if auth == MEMBER:
                            expect(page.locator("#app table")).to_contain_text("Истекло")
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
