"""Reproduce the outstanding stage deadline discrepancy in SAD 4.5."""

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
        app.submit(person, "late", expected=409)
        self.assertEqual(app.one("select count(*) from stage_attempts where submitted_at is not null"), (0,))
        self.assertEqual(app.get(), before)
