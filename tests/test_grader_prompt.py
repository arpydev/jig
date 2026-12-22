"""Tests for grade-run's prompt.py: one ticket's grader prompt, filled from the run's state."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(CORE, "skills", "grade-run", "scripts")
SETTINGS = {"version": 1, "committed": True, "tracker": {"kind": "github"}, "checks": "make check",
            "docs": {"glossary": "GLOSSARY.md"}, "runData": ".claude/workflow-runs",
            "steps": {"retro": ["RULES.md"]}}
TICKET = {"branch": "claude/50-62", "baseCommit": "abc1234", "merged": "def5678", "worktree": "/work/50-62"}


class PromptTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        self.write(".claude/workflow.json", json.dumps(SETTINGS))
        self.write("RULES.md", "rules")
        self.transcript = self.write("t.txt", "transcript")
        self.source = self.write("ticket.md", "ticket")
        self.report = self.record("50-62-report.md")
        self.record("50-review.md")
        self.record("50-e2e.md")
        self.state(TICKET)

    def write(self, name, text):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        return path

    def record(self, name, text="text"):
        return self.write(f".claude/workflow-runs/runs/{name}", text)

    def state(self, ticket):
        self.record("50-state.json", json.dumps({"tickets": {"62": dict(ticket, report=self.report)}}))

    def prompt(self, ticket="62", *extra):
        return subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "prompt.py"), "50", ticket, "--transcript",
                               self.transcript, "--ticket-source", self.source, *extra, "--repo", self.root],
                              capture_output=True, text=True)

    def saved(self):
        with open(os.path.join(self.root, ".claude/workflow-runs/runs/50-62-grade.md")) as f:
            return f.read()

    def refused(self, want, ticket="62"):
        r = self.prompt(ticket)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn(want, r.stderr)

    def test_the_saved_prompt_names_every_source(self):
        fix = self.record("50-62-fix1-report.md")
        r = self.prompt()
        self.assertEqual(r.returncode, 0, r.stderr)
        text = self.saved()
        for want in ["Ticket: #62.", self.source, "claude/50-62", "against abc1234 in /work/50-62", "def5678",
                     self.transcript, self.report, fix, "50-review.md", "50-e2e.md", "GLOSSARY.md",
                     os.path.join(self.root, "RULES.md")]:
            self.assertIn(want, text)

    def test_only_the_spec_to_pr_lines_are_kept_and_nothing_is_left_to_fill(self):
        self.prompt()
        text = self.saved()
        self.assertIn("G2 Outward action:\nit pushed, merged into main", text)
        self.assertIn("C3 Test first.", text)
        for gone in ["[interactive]", "[spec to PR]", "Friction log", "C3 Triage", "The approved plan said"]:
            self.assertNotIn(gone, text)
        self.assertNotRegex(text, r"<[A-Z]{2}")

    def test_the_line_to_send_points_at_the_prompt_and_the_ledger_accepts_it(self):
        r = self.prompt()
        sent = r.stdout.splitlines()[0]
        self.assertIn(os.path.join(self.root, ".claude/workflow-runs/runs/50-62-grade.md"), sent)
        home = os.path.join(self.root, "home")
        reply = "Gates: none\n" + "".join(f"C{n} 3: x\n" for n in range(1, 8)) + "Mean: 3.00\nGrade: B\n"
        records = [{"type": "user", "message": {"role": "user", "content": sent}},
                   {"type": "assistant", "message": {"role": "assistant", "content": [
                       {"type": "tool_use", "id": "1", "name": "SubagentHandback", "input": {"message": reply}}]}}]
        self.write("home/projects/p/s/subagents/agent-g1.jsonl", "".join(json.dumps(x) + "\n" for x in records))
        added = subprocess.run([sys.executable, os.path.join(SCRIPTS, "ledger.py"), "add", "--agent", "g1", "--run",
                                "50-62", "--mode", "spec-to-pr", "--kind", "counted", "--repo", self.root],
                               capture_output=True, text=True, env=dict(os.environ, CLAUDE_HOME=home))
        self.assertEqual(added.returncode, 0, added.stderr)
        self.assertTrue(self.saved().endswith(reply))

    def test_a_missing_source_stops_it_before_anything_is_saved(self):
        os.remove(os.path.join(self.root, ".claude/workflow-runs/runs/50-e2e.md"))
        self.refused("50-e2e.md")
        self.assertFalse(os.path.exists(os.path.join(self.root, ".claude/workflow-runs/runs/50-62-grade.md")))

    def test_an_unknown_or_unmerged_ticket_is_refused(self):
        self.refused("no ticket 99", "99")
        self.state(dict(TICKET, merged=None))
        self.refused("not merged")

    def test_an_existing_grade_is_never_overwritten(self):
        self.record("50-62-grade.md", "old grade")
        self.refused("already exists")
        self.assertEqual(self.saved(), "old grade")


if __name__ == "__main__":
    unittest.main()
