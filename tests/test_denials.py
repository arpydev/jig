"""The denials log: one line per guard denial in denials.jsonl, beside the overrides log."""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_resolve  # noqa: E402
from typed_rows import type_prompt  # noqa: E402

setUpModule = test_resolve.setUpModule
HOOK = os.path.join(test_resolve.HOOKS, "jig-guard.sh")
TOKEN = "ghp_TOKEN1234567890"


class Denials(test_resolve.Project):
    def setUp(self):
        super().setUp()
        jig_binary.built()
        self.put(test_resolve.LEGACY, docs={"glossary": "../elsewhere/GLOSSARY.md"})
        self.folder = os.path.join(self.top, "logs")
        self.log = os.path.join(self.folder, "denials.jsonl")
        checks = os.path.join(self.top, "checks")
        os.makedirs(checks)
        with open(os.path.join(checks, "a-deny.py"), "w") as f:
            f.write("def check(text):\n    return 'no secrets' if 'secret' in text else None\n")
        self.env.update(SHELL="/bin/zsh", OUTBOUND_CHECKS_DIR=checks,
                        JIG_OVERRIDES_LOG=os.path.join(self.folder, "overrides.jsonl"))

    def event(self, tool, tool_input, session="s1"):
        return {"session_id": session, "cwd": self.root, "hook_event_name": "PreToolUse", "tool_name": tool,
                "tool_input": tool_input}

    def bash(self, command):
        return self.event("Bash", {"command": command})

    def write(self, name, content="x"):
        return self.event("Write", {"file_path": os.path.join(self.root, name), "content": content})

    def raw(self, guard, event, *flags):
        text = event if isinstance(event, str) else json.dumps(event)
        return subprocess.run([jig_binary.BINARY, "guard", guard, "--hook", HOOK, *flags], input=text,
                              cwd=self.root, env=self.env, capture_output=True, text=True).stdout

    def logged(self):
        if not os.path.isfile(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(line) for line in f]

    def new_lines(self, guard, event, *flags):
        before = len(self.logged())
        self.raw(guard, event, *flags)
        return self.logged()[before:]

    def mark(self, **marker):
        folder = os.path.join(self.home, "run-sessions")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "s1.json"), "w") as f:
            json.dump(marker, f)

    def end_stage(self):
        os.makedirs(self.runs)
        with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
            json.dump({"sessions": ["s1"], "ended_sessions": ["s1"], "phase": "build"}, f)

    def brief(self, entry):
        return entry["guard"], entry["rule"], entry["failed"], entry["lifted"]

    def test_each_guard_logs_its_denial_once(self):
        cases = (
            ("run", "code-change-needs-run", self.write("a.py")),
            ("zsh", None, self.bash("echo =====")),
            ("inline", None, self.bash("cat > src/a.ts <<'EOF'\nx\nEOF")),
            ("git", "force-push", self.bash("git push -f")),
            ("outbound", "a-deny", self.bash("git push secret")),
            ("docs", "docs-outside-repo", self.write("GLOSSARY.md")),
            ("comment", "no-comments", self.write("a.py", "# hi\n")),
        )
        for guard, rule, event in cases:
            with self.subTest(guard=guard):
                entry, = self.new_lines(guard, event)
                self.assertEqual(self.brief(entry), (f"{guard}-guard", rule, False, False))
                self.assertEqual(sorted(entry), ["failed", "guard", "lifted", "rule", "run", "session", "time"])
                self.assertEqual((entry["session"], entry["run"]), ("s1", None))
                self.assertRegex(entry["time"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")

    def test_the_stage_guard_logs_its_denial(self):
        self.end_stage()
        entry, = self.new_lines("stage", self.bash("ls"))
        self.assertEqual(self.brief(entry), ("stage-guard", "stage-over", False, False))

    def test_a_call_two_guards_deny_gives_two_lines(self):
        lines = self.new_lines("call", self.write("a.py", "# hi\n"))
        self.assertEqual([entry["guard"] for entry in lines], ["run-guard", "comment-guard"])

    def test_a_session_on_a_run_is_logged_with_it(self):
        run = os.path.join(self.runs, "7-implement.json")
        self.mark(run=run)
        entry, = self.new_lines("git", self.bash("git push -f"))
        self.assertEqual(entry["run"], run)

    def test_a_run_outside_the_markers_or_not_a_path_is_not_logged(self):
        os.makedirs(os.path.join(self.home, "run-sessions"), exist_ok=True)
        with open(os.path.join(self.home, "outside.json"), "w") as f:
            json.dump({"run": "another file"}, f)
        entry, = self.new_lines("git", self.event("Bash", {"command": "git push -f"}, session="../outside"))
        self.assertEqual((entry["session"], entry["run"]), ("../outside", None))
        self.mark(run=5)
        entry, = self.new_lines("git", self.bash("git push -f"))
        self.assertIsNone(entry["run"])

    def test_a_failure_is_logged_under_the_guard_that_was_asked(self):
        entry, = self.new_lines("call", "{")
        self.assertEqual(self.brief(entry), ("call-guard", None, True, False))

    def test_a_guard_that_fails_to_answer_is_logged_as_failed(self):
        entry, = self.new_lines("git", self.event("Bash", {"command": 1}))
        self.assertEqual(self.brief(entry), ("git-guard", None, True, False))
        self.assertEqual(entry["session"], "s1")
        entry, = self.new_lines("git", "{")
        self.assertEqual(self.brief(entry), ("git-guard", None, True, False))
        self.assertIsNone(entry["session"])

    def test_a_denial_and_then_its_override_can_be_matched(self):
        type_prompt(lambda event: self.raw("run", event),
                    {"session_id": "s1", "cwd": self.root, "hook_event_name": "UserPromptSubmit",
                     "prompt": "hello"}, self.top)
        first, = self.new_lines("git", self.bash("git push -f"))
        type_prompt(lambda event: self.raw("run", event),
                    {"session_id": "s1", "cwd": self.root, "hook_event_name": "UserPromptSubmit",
                     "prompt": "override git-guard a rewritten branch"}, self.top)
        second, = self.new_lines("git", self.bash("git push -f"))
        same = ("guard", "rule", "session")
        self.assertEqual([first[key] for key in same], [second[key] for key in same])
        self.assertEqual((first["lifted"], second["lifted"]), (False, True))

    def test_no_command_text_is_logged(self):
        type_prompt(lambda event: self.raw("run", event),
                    {"session_id": "s1", "cwd": self.root, "hook_event_name": "UserPromptSubmit",
                     "prompt": "override git-guard why"}, self.top)
        command = f"git push -f https://{TOKEN}@example.invalid/x.git"
        for _ in range(2):
            self.raw("git", self.bash(command))
        self.assertEqual(len(self.logged()), 2)
        with open(self.log) as f:
            self.assertNotIn(TOKEN, f.read())

    @unittest.skipIf(os.geteuid() == 0, "root writes to a read-only folder")
    def test_a_log_that_cannot_be_written_changes_no_answer(self):
        event = self.bash("git push -f")
        written = self.raw("git", event)
        os.remove(self.log)
        os.chmod(self.folder, 0o500)
        self.addCleanup(os.chmod, self.folder, 0o700)
        self.assertIn('"deny"', written)
        self.assertEqual(self.raw("git", event), written)
        self.assertFalse(os.path.exists(self.log))

    def test_an_allowed_call_writes_nothing(self):
        self.assertEqual(self.raw("call", self.bash("ls")), "")
        self.assertFalse(os.path.exists(self.folder))

    def test_judge_writes_nothing(self):
        self.assertIn("force-push", self.raw("git", self.bash("git push -f"), "--judge"))
        self.raw("git", "{", "--judge")
        self.raw("git", self.event("Bash", {"command": 1}), "--judge")
        self.assertFalse(os.path.exists(self.folder))

    def test_a_codex_prompt_writes_nothing(self):
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "run-sessions"), "w"):
            pass
        prompt = {"session_id": "s1", "cwd": self.root, "hook_event_name": "UserPromptSubmit", "prompt": "hello",
                  "transcript_path": os.path.join(self.top, "none")}
        for flag in ("--typed", "--not-typed"):
            with self.subTest(flag=flag):
                self.raw("run", prompt, flag)
                self.raw("run", "{", flag)
                self.assertFalse(os.path.exists(self.folder))


if __name__ == "__main__":
    unittest.main()
