"""Unit tests for the search algorithm. These simulate thresholds and do not test the JAR."""

from collections import Counter
from contextlib import redirect_stdout
import io
import json
import unittest

from load import search


class SearchTests(unittest.TestCase):
    def check_search(self, threshold, maximum):
        calls = Counter()
        output = io.StringIO()

        def run(users, trial):
            calls[users, trial] += 1
            return users <= threshold

        with redirect_stdout(output):
            result = search(run, maximum)
        self.assertEqual(result, threshold >= 20)
        self.assertEqual(calls[20, "recovery"], 1)
        self.assertTrue(all(1 <= users <= maximum for users, _ in calls))
        report = json.loads(output.getvalue())
        self.assertEqual(report["confirmed"], min(threshold, maximum))
        self.assertEqual(report["lowerBoundOnly"], threshold >= maximum)
        self.assertEqual(report["firstUnsuccessful"], None if threshold >= maximum else threshold + 1)
        if report["confirmed"]:
            for i in (1, 2, 3):
                self.assertEqual(calls[report["confirmed"], f"confirm-{i}"], 1)

    def test_between_steps(self):
        self.check_search(27, 40)

    def test_below_nominal(self):
        self.check_search(13, 30)

    def test_no_success(self):
        self.check_search(0, 20)

    def test_ceiling_is_only_a_lower_bound(self):
        self.check_search(60, 40)

    def test_one_failed_confirmation_disqualifies_level(self):
        output = io.StringIO()

        def run(users, trial):
            return users < 30 or (users == 30 and trial not in ("confirm-2", "upper-2"))

        with redirect_stdout(output):
            self.assertTrue(search(run, 40))
        data = json.loads(output.getvalue())
        self.assertEqual((data["confirmed"], data["firstUnsuccessful"]), (29, 30))


if __name__ == "__main__":
    unittest.main(verbosity=2)
