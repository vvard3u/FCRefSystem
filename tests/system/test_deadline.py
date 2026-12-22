"""UC-05. A restart must preserve the deadline of the current attempt."""

import unittest

from harness import application


class DeadlineTest(unittest.TestCase):
    def test_expired_attempt_rejects_submission(self):
        app = self.enterContext(application())
        person = app.register()
        app.stop()
        app.db.execute("update candidate_stage_progress set assigned_at=now()-interval '8 days'")
        app.db.execute("update stage_attempts set started_at=now()-interval '8 days', due_at=now()-interval '1 day'")
        app.start()
        before = app.get()
        self.assertEqual(app.card(person)["status"], "FAILED")
        self.assertEqual(app.one("select state, verdict from candidate_stage_progress"), ("EXPIRED", None))
        self.assertEqual(app.one("select count(*) from selection_events where event_type='STAGE_EXPIRED'"), (1,))
        error = app.submit(person, "late", expected=409)
        self.assertEqual(error["code"], "STAGE_EXPIRED")
        self.assertEqual(app.one("select count(*) from processed_commands where request_id=%s", person.id + "-late"), (0,))
        self.assertEqual(app.one("select count(*) from stage_attempts where submitted_at is not null"), (0,))
        self.assertEqual(app.get(), before)

    def test_expired_vote_closes_once_on_restart(self):
        app = self.enterContext(application())
        person = app.ready()
        app.stop()
        app.db.execute("update voting_sessions set opened_at=now()-interval '4 days', closes_at=now()-interval '1 day'")
        for _ in range(2):
            app.start()
            self.assertEqual(app.card(person)["status"], "FAILED")
            self.assertEqual(app.one("select status, accepted, closed_by_user_id from voting_sessions"),
                             ("CLOSED", False, None))
            self.assertEqual(app.one("select count(*) from selection_events where event_type='VOTE_CLOSED'"), (1,))
            app.stop()

    def test_retry_uses_its_own_deadline_after_restart(self):
        app = self.enterContext(application())
        app.rules("task")
        person = app.register()
        app.submit(person, "original")
        self.assertEqual(app.judge(person, "RETRY")["attemptNumber"], 2)
        self.assertEqual(app.rows("""select attempt_number, due_at = started_at + interval '7 days'
                                     from stage_attempts order by attempt_number"""), [(1, True), (2, True)])
        app.stop()
        app.db.execute("""update stage_attempts set started_at=now()-interval '8 days',
                          due_at=now()-interval '1 day' where attempt_number=1""")
        app.start()
        self.assertEqual(app.submit(person, "revision")["state"], "SUBMITTED")
        self.assertEqual(app.rows("select attempt_number,submitted_result from stage_attempts order by attempt_number"),
                         [(1, "original"), (2, "revision")])
