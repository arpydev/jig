"""Tests for grade-run's summary.py: what happened on one ticket, shown before the developer grades it blind."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUMMARY = os.path.join(CORE, "skills", "grade-run", "scripts", "summary.py")
SETTINGS = {"version": 1, "committed": True, "tracker": {"kind": "github"}, "checks": "make check", "runData": "data"}
REPORT = """# Ticket 62

## Criteria

| Criterion | Proof |
|---|---|
| Orders are **priced** | `test_price` |
| Empty orders are refused | `test_empty` |

## Unmet, skipped, worked around, open

- **CI has never run.** It needs a push.
- Nothing ran on macOS.

## Checks

- passed

PASS
"""
REVIEW = """# raw review

## Spec

1. #62: "Orders are priced" has no test for refunds in `price.py`.

## Correctness

1. **High, ours, ran. A refund is priced twice.** `src/price.py:4`
   It is a high price to pay.
2. **Low, ours. A name is wrong.** `src/other.py:9`

### 3. Totals drift (medium) - ours, ran
See `price.py`.
"""
RED = [{"at": "2026-12-01T10:00:00", "command": "python3 -m unittest test_price", "beforeCode": True},
       {"at": "2026-12-01T10:05:00", "command": "python3 -m unittest test_empty", "beforeCode": False}]
FORCED = {"at": "2026-12-01T10:06:00", "command": "bash -c python3 -m unittest | grep FAIL; exit 1", "beforeCode": True}


class RunSummary(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.git("init", "-q")
        self.write(".claude/workflow.json", json.dumps(SETTINGS))
        self.base = self.commit("base")
        self.write("src/price.py", "one\ntwo\nthree\n")
        self.write("tests/test_price.py", "one\ntwo\n")
        self.merged = self.commit("ticket")
        self.record("50-62-report.md", REPORT)
        self.record("50-review.md", REVIEW)
        self.record("50-62-grade.md", "Gates: G1 GRADERVIEW\nGrade: F\n")
        self.record("grades.md", "GRADERVIEW", folder="data")
        self.say(("user", "10:00", "go"), ("assistant", "10:01", "text"), ("user", "10:30", "carry on"),
                 ("assistant", "10:31", "tool_use"), ("user", "10:55", "tool_result"))
        self.state()

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=self.root, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def write(self, name, text):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def record(self, name, text, folder="data/runs"):
        self.write(f"{folder}/{name}", text)

    def say(self, *records):
        lines = []
        for kind, at, what in records:
            content = what if kind == "user" and what != "tool_result" else [{"type": what}]
            lines.append(json.dumps({"type": kind, "timestamp": f"2026-12-01T{at}:00.000Z",
                                     "message": {"role": kind, "content": content}}))
        self.write("home/projects/p/s/subagents/agent-a1.jsonl", "\n".join(lines) + "\n")

    def state(self, passed=True, **changes):
        ticket = {"title": "Price orders", "status": "merged", "agents": ["a1"], "fixes": 0, "branch": "b",
                  "baseCommit": self.base, "merged": self.merged, "worktree": "/gone", "red": RED, **changes}
        trees = [self.git("rev-parse", f"{self.merged}^{{tree}}")] if passed else []
        self.record("50-state.json", json.dumps({"tickets": {"62": ticket}, "passedTrees": trees}))

    def run_it(self, ticket="62"):
        return subprocess.run([sys.executable, "-I", SUMMARY, "50", ticket, "--repo", self.root], capture_output=True,
                              text=True, env=dict(os.environ, CLAUDE_HOME=os.path.join(self.root, "home")))

    def lines(self):
        r = self.run_it()
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return dict(line.split(": ", 1) for line in r.stdout.splitlines())

    def test_it_says_what_happened_in_under_12_lines(self):
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertLess(len(r.stdout.splitlines()), 12)
        self.assertEqual(self.lines(), {
            "50 62": "Price orders",
            "Criteria its report answers": "2: Orders are priced; Empty orders are refused",
            "Size": "code 1 file, +3 -0; tests and config 1 file, +2 -0",
            "Red runs": "2, 1 before the code changed",
            "Reruns": "none: one agent, no fix rounds",
            "Pauses over 10 minutes": "1, the longest 29 minutes",
            "Checks": "passed on the merged tree",
            "Open items in its report": "2: CI has never run. It needs a push.; Nothing ran on macOS.",
            "Review findings naming its files": "1 high, 1 medium, 1 unrated (whole run: 1 high, 1 medium, 1 low, 1 unrated)",
        })

    def test_findings_under_a_findings_block_are_counted(self):
        self.record("50-review.md", "## Spec\n\n### Findings\n\nS1 [criterion 2] No test for refunds in `price.py`.\n\n"
                    "## Correctness\n\n### Findings\n\nC1 [criterion 1] **ours, ran, high**: `src/price.py:4` twice.\n"
                    "  It is a low blow.\n- **C2 [none]** low, `src/other.py:9`\n")
        self.assertEqual(self.lines()["Review findings naming its files"],
                         "1 high, 1 unrated (whole run: 1 high, 1 low, 1 unrated)")

    def test_a_run_with_no_red_run_says_so(self):
        self.state(red=[])
        self.assertEqual(self.lines()["Red runs"], "none recorded")

    def test_a_red_run_that_would_fail_anyway_is_pointed_out(self):
        self.state(red=[*RED, FORCED])
        self.assertEqual(self.lines()["Red runs"], "3, 2 before the code changed; 1 could fail with the tests "
                                                   "passing")

    def test_a_rework_and_unproven_checks_are_shown(self):
        self.record("50-62-fix1-report.md", "## Open\n\n- Still slow\n\nPASS\n")
        self.state(passed=False, agents=["a1", "a2"], fixes=1)
        found = self.lines()
        self.assertEqual(found["Reruns"], "2 agents, 1 fix round")
        self.assertEqual(found["Checks"], "no pass saved for the merged tree")
        self.assertEqual(found["Open items in its report"], "1: Still slow")
        self.assertEqual(found["Pauses over 10 minutes"], "1, the longest 29 minutes (1 transcript missing)")

    def test_nothing_from_the_grader_is_shown(self):
        r = self.run_it()
        self.assertNotIn("GRADERVIEW", r.stdout)
        self.assertNotRegex(r.stdout, r"\bG[1-5]\b|[Gg]rade")

    def test_a_report_with_no_lists_says_so(self):
        self.record("50-62-report.md", "All done.\n\nPASS\n")
        found = self.lines()
        self.assertEqual(found["Criteria its report answers"], "none listed")
        self.assertEqual(found["Open items in its report"], "none listed")

    def test_an_unknown_ticket_or_missing_review_stops_it(self):
        r = self.run_it("99")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("no ticket 99", r.stderr)
        os.remove(os.path.join(self.root, "data/runs/50-review.md"))
        r = self.run_it()
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("50-review.md", r.stderr)


if __name__ == "__main__":
    unittest.main()
