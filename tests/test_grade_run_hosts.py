"""Grading one run whose sessions ran on both hosts."""
import json
import os
import unittest

from test_grade_run import LedgerBase, REPORT, SCRIPTS, run, write_jsonl


class MixedEvidence(LedgerBase):
    def test_independent_grading(self):
        self.env["CODEX_HOME"] = os.path.join(self.root, "codex")
        codex = os.path.join(self.env["CODEX_HOME"], "sessions", "2026", "12", "21")
        claude = os.path.join(self.claude_home, "projects", "example")
        runs = os.path.join(os.path.dirname(self.ledger), "runs")
        for directory in (codex, claude, runs):
            os.makedirs(directory)
        with open(os.path.join(runs, "demo-implement.json"), "w") as stream:
            json.dump({"sessions": ["thread", "review"], "hosts": {"thread": "codex", "review": "claude"}}, stream)
        rollout = write_jsonl(codex, "rollout-date-thread.jsonl", [
            {"type": "session_meta", "payload": {"id": "thread"}},
            {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": "checked"}},
            {"type": "response_item", "payload": {"type": "function_call_output", "output": "tests passed"}}])
        write_jsonl(claude, "review.jsonl", [
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "checked"}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": "tests passed"}]}}])

        def render():
            return run("-I", os.path.join(SCRIPTS, "transcript.py"), "--run", "demo", env=self.env, cwd=self.root)

        result = render()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertLess(result.stdout.index("[CODEX]\nchecked"), result.stdout.index("[CLAUDE]\nchecked"))
        self.assertEqual(result.stdout.count("[TOOL RESULT]\ntests passed"), 2)
        refused = self.ledger_cmd("add", "--agent", "thread", "--run", "demo", "--mode", "interactive",
                                  "--kind", "counted", "--dev", "C")
        self.assertNotEqual(refused.returncode, 0)
        self.assertFalse(os.path.exists(self.ledger))
        self.assertEqual(self.add("demo", mode="interactive", extra=("--dev", "C")).returncode, 0)
        with open(self.grade_file("demo")) as stream:
            self.assertIn(REPORT.strip(), stream.read())
        with open(rollout) as stream:
            original = stream.read()
        with open(rollout, "w") as stream:
            stream.write(original.replace('"thread"', '"other"'))
        self.assertIn("Wrong Codex transcript", render().stderr)
        os.unlink(rollout)
        missing = render()
        self.assertEqual(missing.returncode, 1)
        self.assertEqual(missing.stdout, "")
        self.assertIn("thread", missing.stderr)
        with open(os.path.join(runs, "demo-implement.json"), "w") as stream:
            json.dump({"sessions": ["review", "review"], "hosts": {"review": "claude"}}, stream)
        self.assertIn("duplicate sessions", render().stderr)


if __name__ == "__main__":
    unittest.main()
