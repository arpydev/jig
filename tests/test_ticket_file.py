"""The acceptance criteria count in a tickets file, checked by `drive.py tickets --check`."""
import json
import unittest

from test_drive import RunRepo, setUpModule  # noqa: F401


class CriteriaCount(RunRepo):
    def setUp(self):
        super().setUp()
        self.write("src/a.py", "", commit=True)

    def tickets_with(self, *counts):
        tickets = [{"id": str(n), "title": "t", "touches": ["src"], **({} if count is None else {"criteria": count})}
                   for n, count in enumerate(counts, 1)]
        return self.write("w.json", json.dumps(tickets))

    def test_a_ticket_with_more_than_six_criteria_gets_a_warning_to_split_it(self):
        out = self.ok("tickets", "--check", self.tickets_with(6, 7, None))
        self.assertIn("warning: ticket 2 has 7 acceptance criteria", out)
        self.assertIn("consider splitting it", out)
        self.assertEqual(out.count("warning:"), 1, out)
        self.assertIn("ok: 3 tickets", out)

    def test_a_count_that_is_not_a_whole_number_is_refused(self):
        for count in ("7", [], 7.5, True, -1):
            with self.subTest(count=count):
                r = self.drive("tickets", "--check", self.tickets_with(count))
                self.assertEqual(r.returncode, 1)
                self.assertIn("ticket 1's criteria must be a whole number", r.stderr)

    def test_the_count_stays_out_of_the_run_state(self):
        self.ok("start", "s1", "--tickets", self.tickets_with(7), "--base", "main")
        self.assertNotIn("criteria", self.state()["tickets"]["1"])


if __name__ == "__main__":
    unittest.main()
