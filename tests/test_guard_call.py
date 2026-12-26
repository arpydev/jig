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

    def raw(self, data, cwd=None):
        done = subprocess.run([jig_binary.BINARY, "guard", "call", "--hook", HOOK], input=data, capture_output=True,
                              env=self.env, cwd=cwd or self.root, check=True)
        return done.stdout.decode()

    def logged(self):
        with open(os.path.join(self.env["CLAUDE_HOME"], "guard-errors.log")) as f:
            return f.read().splitlines()

    def test_the_run_guard_ignores_a_tool_it_does_not_watch(self):
        said = self.ask("Read", {"file_path": os.path.join(self.root, "a.py")})
        self.assertEqual(said, {})

    def test_an_empty_or_missing_tmpdir_changes_no_answer(self):
        for tmpdir in ("", None):
            with self.subTest(tmpdir=tmpdir):
                self.env.pop("TMPDIR", None)
                if tmpdir is not None:
                    self.env["TMPDIR"] = tmpdir
                self.assertEqual(self.bash("cat > /tmp/a <<'EOF'\nx\nEOF"), (None, ""))
                self.assertEqual(self.bash("cat > src/a.ts <<'EOF'\nx\nEOF")[0], "deny")

    def test_a_home_path_in_a_command_is_still_judged(self):
        for command in ("git -C ~root push -f", "git -C ~nobody-here push -f", "cd ~ && git push -f"):
            with self.subTest(command=command):
                self.assertIn("git-guard", self.bash(command)[1])

    def test_a_deleted_working_folder_is_still_judged(self):
        event = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "git push -f"},
                 "cwd": os.path.join(self.top, "gone"), "session_id": "s1"}
        self.assertIn("git-guard", self.raw(json.dumps(event).encode()))

    def test_input_python_accepted_is_still_judged(self):
        base = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "git push -f"},
                "cwd": self.root, "session_id": "s1", "extra": 0}
        text = json.dumps(base)
        for name, value in (("nan", "NaN"), ("surrogate", '"\\ud800"'), ("deep", "[" * 200 + "]" * 200),
                            ("bytes", '"\udcff"')):
            with self.subTest(name=name):
                data = text.replace('"extra": 0', f'"extra": {value}').encode(errors="surrogateescape")
                self.assertIn("git-guard", self.raw(data))

    def test_unreadable_settings_leave_one_line_per_guard_and_the_rest_answering(self):
        with open(self.put(test_resolve.LEGACY), "w") as f:
            f.write("{")
        self.assertIn("The shell is zsh.", self.bash("echo ===== && git push")[1])
        self.assertEqual(sum(" git-guard gave no answer: Unreadable" in line for line in self.logged()), 1)

    def test_the_registered_command_answers_for_every_guard_that_moved(self):
        with open(os.path.join(test_resolve.HOOKS, "hooks.json")) as f:
            entry, = [e for e in json.load(f)["entries"] if e["event"] == "PreToolUse"]
        self.put(test_resolve.LEGACY, docs={"glossary": "../elsewhere/GLOSSARY.md"})
        self.env["JIG_BIN_DIR"] = jig_binary.FOLDER
        cases = (
            ("zsh", "deny", "The shell is zsh.", "Bash", {"command": "echo ====="}),
            ("inline", "deny", "Inline code denied", "Bash", {"command": "cat > src/a.ts <<'EOF'\nx\nEOF"}),
            ("git", "deny", "git-guard: ", "Bash", {"command": "git push -f"}),
            ("outbound", "ask", "outbound-guard: ", "Bash", {"command": "gh issue create -t x -b y"}),
            ("docs", "deny", "docs-guard: ", "Write",
             {"file_path": os.path.join(self.root, "GLOSSARY.md"), "content": "x"}),
            ("comment", "deny", "comment-guard: ", "Write",
             {"file_path": os.path.join(self.root, "a.py"), "content": "# hi\n"}),
        )
        for guard, decision, part, tool, tool_input in cases:
            with self.subTest(guard=guard):
                event = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
                         "cwd": self.root, "session_id": "s1"}
                done = subprocess.run(entry["command"].replace("{hooks}", test_resolve.HOOKS), shell=True,
                                      input=json.dumps(event), capture_output=True, text=True, env=self.env,
                                      check=True)
                said = json.loads(done.stdout)["hookSpecificOutput"]
                self.assertEqual(said["permissionDecision"], decision, said)
                self.assertIn(part, said["permissionDecisionReason"])

    def test_judge_lists_every_denial_and_ask_with_its_rule(self):
        found = self.ask("Bash", {"command": "echo ===== && git pull"}, "--judge")["found"]
        self.assertEqual([(f["guard"], f["decision"], f.get("rule")) for f in found],
                         [("zsh-guard", "deny", None), ("git-guard", "ask", None)])


if __name__ == "__main__":
    unittest.main()
