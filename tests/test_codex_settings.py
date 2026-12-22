"""The Codex guard and setup follow the same settings rule as the Claude guards (hooks/resolve.py)."""
import json
import os
import subprocess
import sys

import test_codex_guard
import test_codex_setup

SCRIPT = test_codex_guard.SCRIPT
ADD = "*** Begin Patch\n*** Add File: a.py\n+x = 1\n*** End Patch"


class NeutralSettings(test_codex_guard.GuardBase):
    def setUp(self):
        super().setUp()
        self.neutral = self.repo / ".jig/workflow.json"
        self.neutral.parent.mkdir()

    def answer(self, command="pwd", tool="Bash", event="PreToolUse", **fields):
        payload = dict(transcript_path=str(self.transcript), session_id="parent", cwd=str(self.repo),
                       hook_event_name=event, tool_name=tool, tool_input={"command": command})
        out = subprocess.run([sys.executable, "-I", SCRIPT], cwd=self.repo, env=self.env, capture_output=True,
                             input=json.dumps(payload | fields), text=True, check=True).stdout
        return json.loads(out or "{}")

    def test_the_neutral_file_alone_turns_the_guard_on(self):
        self.settings.rename(self.neutral)
        self.assertIn("run-guard", self.denied(ADD, "apply_patch"))
        self.assertNotIn("systemMessage", self.answer())

    def test_a_conflict_keeps_the_claude_file_and_warns_on_denied_and_allowed_calls(self):
        self.neutral.write_text('{"runData": "elsewhere"}')
        for out, decision in ((self.answer(ADD, "apply_patch"), "deny"), (self.answer(), None)):
            self.assertEqual(out.get("hookSpecificOutput", {}).get("permissionDecision"), decision)
            self.assertIn('- runData: .claude has "data", .jig has "elsewhere"', out["systemMessage"])
        prompt = self.answer(event="UserPromptSubmit", prompt="hello")
        self.assertIn("Using .claude/workflow.json", prompt["systemMessage"])

    def test_a_patch_cannot_change_the_neutral_settings(self):
        self.answer(event="UserPromptSubmit", prompt="adhoc")
        self.assertEqual(self.answer(ADD, "apply_patch"), {})
        os.symlink("../real.json", self.neutral)
        for body in ("*** Add File: .jig/workflow.json\n+{}", "*** Add File: .Jig/Workflow.json\n+{}",
                     "*** Update File: a.py\n*** Move to: .jig/workflow.json\n@@\n+x",
                     "*** Add File: .jig\n+x", "*** Add File: pkg/.jig/workflow.json\n+{}",
                     "*** Add File: real.json\n+{}"):
            with self.subTest(body=body):
                self.assertIn("Project settings",
                              self.denied(f"*** Begin Patch\n{body}\n*** End Patch", "apply_patch"))
        self.assertEqual(self.answer(ADD.replace("a.py", ".jig/notes.txt"), "apply_patch"), {})


class NeutralSetup(test_codex_setup.CodexSetup):
    def test_opt_in(self):
        legacy, neutral = self.repo / ".claude/workflow.json", self.repo / ".jig/workflow.json"
        neutral.parent.mkdir()
        neutral.write_text('{"runData":"other"}')
        self.assertIn('- runData: .claude has "runs", .jig has "other"', self.setup_cli("install", status=1))
        self.assertEqual(json.loads(self.config.read_text()), self.original)
        legacy.unlink()
        self.setup_cli("install")
        self.assertIn("offline replay passed", self.setup_cli("doctor", status=1))


def load_tests(loader, _tests, _pattern):
    """Only this file's cases: CodexSetup's own run in test_codex_setup."""
    suite = loader.loadTestsFromTestCase(NeutralSettings)
    suite.addTest(NeutralSetup("test_opt_in"))
    return suite


if __name__ == "__main__":
    import unittest
    unittest.main()
