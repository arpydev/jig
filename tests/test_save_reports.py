"""`save_reports.py`: each reviewer's handed-back report, saved word for word from its own transcript."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(CORE, "skills", "review-change", "scripts", "save_reports.py")
REPORT = "`S1 [none]` a \"quoted\" line\n  indented, with $HOME and <tags>"


class SaveReports(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        self.out = os.path.join(self.home, "runs", "7-review.md")

    def agent(self, agent, *messages):
        folder = os.path.join(self.home, "projects", "p", "s", "subagents")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, f"agent-{agent}.jsonl"), "w") as f:
            for message in messages:
                block = {"type": "tool_use", "name": "SubagentHandback", "input": {"message": message}}
                f.write(json.dumps({"type": "assistant", "message": {"content": [block]}}) + "\n")

    def save(self, *reports):
        return subprocess.run([sys.executable, "-I", SCRIPT, self.out, *reports], capture_output=True, text=True,
                              env=dict(os.environ, CLAUDE_HOME=self.home))

    def test_each_last_report_is_saved_word_for_word_under_its_heading(self):
        self.agent("a1", "first try", REPORT)
        self.agent("b2", "No findings")
        done = self.save("Standards=a1", "Spec=b2")
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(self.out) as f:
            self.assertEqual(f.read(), f"## Standards\n\n{REPORT}\n\n## Spec\n\nNo findings\n")

    def test_a_missing_report_writes_nothing(self):
        self.agent("a1", REPORT)
        self.agent("b2")
        for reports in (("Standards=a1", "Spec=b2"), ("Standards=a1", "Spec=nobody"), ("Standards=*",)):
            with self.subTest(reports=reports):
                self.assertEqual(self.save(*reports).returncode, 1)
                self.assertFalse(os.path.exists(self.out))


if __name__ == "__main__":
    unittest.main()
