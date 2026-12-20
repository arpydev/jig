"""Tests for the retro's code index trial table, trial.py."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.join(ROOT, "skills", "retro", "scripts")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lookups  # noqa: E402
import trial  # noqa: E402
import test_lookups  # noqa: E402


def cost_of(path):
    return lambda: lookups.explore([path], test_lookups.SCRIPTS)["cost"]


def table(*rows, last_check="none"):
    header = ["# Code index trial", "", f"Last check: {last_check}", "",
              "| Run | Date | Code index queries | Exploration calls | Characters returned | Tokens | Minutes |",
              "|---|---|---|---|---|---|---|"]
    return "\n".join(header + [f"| {run} | {day} | {queries} | 0 | 0 | 0 | 0 |" for run, day, queries in rows]) + "\n"


class CodeIndexTrialTest(unittest.TestCase):
    def transcript(self, *entries):
        return test_lookups.RunCostTest.transcript(self, *entries)

    def indexed_run(self):
        return test_lookups.RunCostTest.indexed_run(self)

    def test_run_names_are_stripped_and_a_pipe_is_refused(self):
        run_data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, run_data)
        path = self.indexed_run()
        trial.record(run_data, " ABC-1 ", cost_of(path))
        self.assertIn("already recorded", trial.record(run_data, "ABC-1", cost_of(path)))
        with self.assertRaises(SystemExit) as refused:
            trial.record(run_data, "ABC|2", cost_of(path))
        self.assertIn("|", str(refused.exception.code))
        with open(os.path.join(run_data, "code-index.md"), encoding="utf-8") as f:
            self.assertEqual([line.split("|")[1] for line in f if line.startswith("| ABC")], [" ABC-1 "])

    def test_record_twice_keeps_one_row(self):
        run_data = tempfile.mkdtemp()
        self.addCleanup(lambda: [os.unlink(os.path.join(run_data, f)) for f in os.listdir(run_data)] and os.rmdir(run_data))
        path = self.indexed_run()
        command = [sys.executable, "-I", os.path.join(HERE, "lookups.py"), "--record", run_data, "ABC-1", path]
        first = subprocess.run(command, capture_output=True, text=True)
        second = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual((first.returncode, second.returncode), (0, 0), first.stderr + second.stderr)
        self.assertIn("already recorded", second.stdout)
        with open(os.path.join(run_data, "code-index.md"), encoding="utf-8") as f:
            rows = [line for line in f if line.startswith("| ABC-1 ")]
        self.assertEqual(rows, ["| ABC-1 | 2026-12-10 | 2 | 0 | 0 | 1200 | 30 |\n"])

    def test_baseline_rows_are_marked(self):
        run_data = tempfile.mkdtemp()
        self.addCleanup(lambda: [os.unlink(os.path.join(run_data, f)) for f in os.listdir(run_data)] and os.rmdir(run_data))
        trial.record(run_data, "ABC-0", cost_of(self.indexed_run()), baseline=True)
        with open(os.path.join(run_data, "code-index.md"), encoding="utf-8") as f:
            self.assertIn("| ABC-0 (baseline) | 2026-12-10 |", f.read())

    def test_check_due_a_month_after_the_last_check(self):
        rows = table(("R", "2027-02-01", 1), last_check="2027-01-10 after 0 rows")
        self.assertEqual(trial.trial_status(rows, date(2027, 2, 9)), "")
        self.assertEqual(trial.trial_status(rows, date(2027, 2, 10)), "code index check due")

    def test_first_check_due_by_the_first_check_date(self):
        self.assertEqual(trial.trial_status(table(), date(2027, 1, 3)), "")
        self.assertEqual(trial.trial_status(table(), date(2027, 1, 4)), "code index check due")

    def test_trial_ended(self):
        rows = table(last_check="2027-06-01 after 0 rows")
        self.assertEqual(trial.trial_status(rows, date(2027, 6, 3)), "")
        self.assertEqual(trial.trial_status(rows, date(2027, 6, 4)),
                         "code index trial ended: decide keep, expand or remove")

    def test_checked_sets_the_last_check(self):
        run_data = tempfile.mkdtemp()
        self.addCleanup(lambda: [os.unlink(os.path.join(run_data, f)) for f in os.listdir(run_data)] and os.rmdir(run_data))
        trial.record(run_data, "R", cost_of(self.indexed_run()))
        trial.checked(run_data, date(2027, 1, 4))
        with open(os.path.join(run_data, "code-index.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("Last check: 2027-01-04", text)
        self.assertEqual(trial.trial_status(text, date(2027, 1, 5)), "")

    def test_a_check_counts_the_rows_recorded_after_it_whatever_their_dates(self):
        today = date(2026, 12, 20)
        before = [(f"B{i}", "2026-12-15", 1) for i in range(5)]
        after = [(f"A{i}", "2026-12-04", 1) for i in range(10)]
        self.assertEqual(trial.trial_status(table(*before, *after[:9], last_check="2026-12-15 after 5 rows"), today), "")
        self.assertEqual(trial.trial_status(table(*before, *after, last_check="2026-12-15 after 5 rows"), today),
                         "code index check due")

    def test_checked_records_the_row_count_and_later_rows_count(self):
        run_data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, run_data)
        trial.record(run_data, "R", cost_of(self.indexed_run()))
        self.assertEqual(trial.checked(run_data, date(2026, 12, 10)).split(" in ")[0], "last check set to 2026-12-10 after 1 rows")
        for i in range(10):
            message = trial.record(run_data, f"S{i}", cost_of(self.indexed_run()), today=date(2026, 12, 11))
        with open(os.path.join(run_data, "code-index.md"), encoding="utf-8") as f:
            self.assertIn("Last check: 2026-12-10 after 1 rows\n", f.read())
        self.assertIn("code index check due", message)

    def test_month_rule_clamps_to_the_end_of_a_shorter_month(self):
        self.assertEqual(trial.trial_status(table(last_check="2027-01-31 after 0 rows"), date(2027, 2, 27)), "")
        self.assertEqual(trial.trial_status(table(last_check="2027-01-31 after 0 rows"), date(2027, 2, 28)), "code index check due")
        self.assertEqual(trial.month_after(date(2028, 1, 31)), date(2028, 2, 29))
        self.assertEqual(trial.month_after(date(2026, 12, 31)), date(2027, 1, 31))

    def test_retro_step_points_at_the_table_and_logs_index_misses(self):
        with open(os.path.join(ROOT, "skills", "retro", "SKILL.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("lookups.py --record", text)
        trial = next(line for line in text.splitlines() if line.startswith("- **Code index trial.**"))
        self.assertRegex(trial, r"Only after they review it, run .*lookups\.py --checked <runData>")
        self.assertEqual(text.count("lookups.py --checked"), 1)
        self.assertIn("code index check due", text)
        self.assertIn("<runData>/code-index.md", text)
        self.assertIn("the code index could have answered", text)

    def test_retro_run_cost_step_runs_timing_on_the_same_sessions(self):
        with open(os.path.join(ROOT, "skills", "retro", "SKILL.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text.count("scripts/run-stats.py <runData> <run> <session ids or transcript paths…>"), 1)
        self.assertNotIn("scripts/timing.py", text)
        self.assertNotIn("scripts/cost.py", text)
        self.assertIn("oldest first", text)
        self.assertIn("<runData>/runs/<run>-timing.html", text)
        self.assertIn("Slower than usual", text)

    def test_retro_run_cost_step_makes_the_biggest_token_spender_a_candidate(self):
        with open(os.path.join(ROOT, "skills", "retro", "SKILL.md"), encoding="utf-8") as f:
            step = next(line for line in f if "<runData>/runs/<run>-timing.html" in line)
        self.assertIn("More tokens than usual", step)
        self.assertRegex(step, r"Treat .*the biggest token spender.* as retro candidates")

    def test_trial_dates_are_in_one_place(self):
        files = subprocess.run(["git", "-C", ROOT, "ls-files"], capture_output=True, text=True, check=True).stdout.split()
        pattern = __import__("re").compile(r"2027-0[16]-04|4 (January|June) 2027|2027, [16], 4")
        hits = []
        for name in files:
            if name.startswith(("tests/", ".claude/workflow-runs/")) or not os.path.isfile(os.path.join(ROOT, name)):
                continue
            with open(os.path.join(ROOT, name), encoding="utf-8", errors="ignore") as f:
                hits += [name for line in f if pattern.search(line)]
        self.assertEqual(hits, ["skills/retro/scripts/trial.py", "skills/retro/scripts/trial.py"])
        with open(os.path.join(HERE, "trial.py"), encoding="utf-8") as f:
            self.assertIn("When the trial ends, delete this file", f.read())



if __name__ == "__main__":
    unittest.main()
