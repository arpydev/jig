"""`jig guard call`: every guard judges one tool call and gives one answer."""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_resolve  # noqa: E402

setUpModule = test_resolve.setUpModule
HOOK = os.path.join(test_resolve.HOOKS, "jig-guard.sh")


class Chain(test_resolve.Project):
    def setUp(self):
        super().setUp()
        jig_binary.built()
        self.put(test_resolve.LEGACY)
        self.env["SHELL"] = "/bin/zsh"

    def ask(self, tool, tool_input, *flags):
        event = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
                 "cwd": self.root, "session_id": "s1"}
        done = subprocess.run([jig_binary.BINARY, "guard", "call", "--hook", HOOK, *flags], input=json.dumps(event),
                              capture_output=True, text=True, env=self.env, check=True)
        return json.loads(done.stdout or "{}")

    def bash(self, command):
        said = self.ask("Bash", {"command": command}).get("hookSpecificOutput", {})
        return said.get("permissionDecision"), said.get("permissionDecisionReason", "")

    def allow(self, guard):
        folder = os.path.join(self.env["CLAUDE_HOME"], "run-sessions")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "s1.json"), "w") as f:
            json.dump({"overrides": [{"guard": guard, "reason": "test"}]}, f)

    def test_two_guards_that_deny_both_give_their_reason(self):
        decision, reason = self.bash("echo ===== && git push -f")
        self.assertEqual(decision, "deny")
        self.assertIn("The shell is zsh.", reason)
        self.assertIn("git-guard: Use --force-with-lease", reason)

    def test_a_deny_beats_an_ask(self):
        decision, reason = self.bash("git pull && echo =====")
        self.assertEqual(decision, "deny")
        self.assertNotIn("git pull without", reason)

    def test_an_override_lifts_only_its_own_guard(self):
        self.allow("git-guard")
        decision, reason = self.bash("echo ===== && git push -f")
        self.assertEqual(decision, "deny")
        self.assertNotIn("git-guard", reason)
        self.assertIn("git-guard", self.bash("git push -f")[1])

    def test_a_guard_that_cannot_read_the_call_leaves_the_others_answering(self):
        event = {"file_path": os.path.join(self.root, "GLOSSARY.md"), "command": 1}
        self.put(test_resolve.LEGACY, docs={"glossary": "../elsewhere/GLOSSARY.md"})
        said = self.ask("Write", event)
        self.assertIn("docs-guard", said["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertEqual(self.bash("git status"), (None, ""))

    def test_judge_lists_every_denial_and_ask_with_its_rule(self):
        found = self.ask("Bash", {"command": "echo ===== && git pull"}, "--judge")["found"]
        self.assertEqual([(f["guard"], f["decision"], f.get("rule")) for f in found],
                         [("zsh-guard", "deny", None), ("git-guard", "ask", None)])


if __name__ == "__main__":
    unittest.main()
