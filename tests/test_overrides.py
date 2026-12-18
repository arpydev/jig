"""Tests for the retro's overrides.py: which guard rules the developer keeps overriding. Fixtures are synthetic."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "retro", "scripts", "overrides.py")


def entry(guard, rule, date, reason):
    return {"guard": guard, "rule": rule, "command": "x", "date": f"{date}T10:00:00+00:00", "reason": reason,
            "session": "s"}


class Report(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = os.path.join(self.tmp.name, "overrides.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, *entries):
        with open(self.log, "w") as f:
            f.writelines(json.dumps(e) + "\n" for e in entries)

    def report(self, *args):
        out = subprocess.run([sys.executable, "-I", SCRIPT, "report", *args], capture_output=True, text=True,
                             env=dict(os.environ, JIG_OVERRIDES_LOG=self.log), check=True)
        return out.stdout.strip().splitlines()

    def test_no_log_says_so(self):
        self.assertEqual(self.report(), ["No overrides logged."])

    def test_groups_by_guard_and_rule_and_flags_three_uses(self):
        self.write(entry("git-guard", "force-push", "2026-12-01", "rewrote history"),
                   entry("comment-guard", "no-comments", "2026-12-02", "banner"),
                   entry("comment-guard", "no-comments", "2026-12-05", "licence header"),
                   entry("comment-guard", "no-comments", "2026-12-09", "banner"))
        lines = self.report()
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("comment-guard: no-comments: 3 use(s), last 2026-12-09  CHANGE OR CUT"))
        self.assertIn("Reasons: banner; licence header", lines[0])
        self.assertNotIn("CHANGE OR CUT", lines[1])

    def test_since_counts_only_later_uses(self):
        self.write(entry("comment-guard", "no-comments", "2026-11-01", "a"),
                   entry("comment-guard", "no-comments", "2026-12-02", "b"),
                   entry("comment-guard", "no-comments", "2026-12-05", "c"))
        self.assertIn("2 use(s)", self.report("--since", "2026-12-01")[0])

    def test_usage_without_report(self):
        out = subprocess.run([sys.executable, "-I", SCRIPT], capture_output=True, text=True)
        self.assertEqual(out.returncode, 2)


if __name__ == "__main__":
    unittest.main()
