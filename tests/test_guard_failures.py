"""What a guard does when it can't judge a call: the call goes ahead with no answer, as each guard documents, and
one line in <claude home>/guard-errors.log says so without quoting the developer."""
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_resolve  # noqa: E402

setUpModule = test_resolve.setUpModule
SECRET = "SECRET-PROMPT"
GUARDS = ("stage", "run", "docs", "git", "outbound", "comment", "context", "brevity")
PYTHON = ("context", "brevity")
JIG = tuple(guard for guard in GUARDS if guard not in PYTHON)


def malformed(guard):
    return "Malformed at read-event" if guard in JIG else "Malformed at claude_events.py:"




class Failures(test_resolve.Project):
    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.home, "guard-errors.log")

    def send(self, guard, text):
        """Feed a guard this input. It must exit 0 and say nothing; returns the lines it logged."""
        before = self.logged()
        name = f"{guard}-guard" if guard in ("stage", "run") else f"{guard}-guard.py"
        argv, env = jig_binary.guard(test_resolve.HOOKS, name, self.env)
        r = subprocess.run(argv, input=text, cwd=self.root, env=env, capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        return self.logged()[len(before):]

    def logged(self):
        if not os.path.isfile(self.log):
            return []
        with open(self.log) as f:
            return f.read().splitlines()

    def event(self, tool="Bash", tool_input=None, **more):
        return json.dumps({"session_id": "s1", "cwd": self.root, "hook_event_name": "PreToolUse", "tool_name": tool,
                           "tool_input": tool_input or {"command": "git commit -m x"}, **more})

    def assert_one_line(self, lines, guard, *parts):
        self.assertEqual(len(lines), 1, lines)
        for part in (f" {guard}-guard gave no answer: ", *parts):
            self.assertIn(part, lines[0])
        self.assertNotIn(SECRET, lines[0])

    def test_malformed_input_is_named_by_every_guard(self):
        for guard in GUARDS:
            for text, why in ((f"{SECRET} {{", "the event isn't JSON"), ("", "the event isn't JSON"),
                              (json.dumps([SECRET]), "the event isn't a JSON object")):
                with self.subTest(guard=guard, text=text):
                    self.assert_one_line(self.send(guard, text), guard, malformed(guard), why)

    def test_a_guard_linked_before_these_modules_existed_still_runs(self):
        hooks = os.path.join(self.home, "hooks")
        os.makedirs(hooks)
        for name in ("jig-guard.sh", *(f"{g}-guard.py" for g in PYTHON)):
            os.symlink(os.path.join(test_resolve.HOOKS, name), os.path.join(hooks, name))
        with mock.patch("test_resolve.HOOKS", hooks):
            for guard in GUARDS:
                with self.subTest(guard=guard):
                    self.assert_one_line(self.send(guard, SECRET), guard, malformed(guard))

    def test_a_repository_without_settings_is_no_failure(self):
        write = self.event("Write", {"file_path": os.path.join(self.root, "GLOSSARY.md"), "content": "x"})
        for guard in GUARDS:
            for event in (self.event(), write):
                with self.subTest(guard=guard, event=event):
                    self.assertEqual(self.send(guard, event), [])

    def test_unreadable_settings_are_named(self):
        path = self.put(test_resolve.LEGACY)
        with open(path, "w") as f:
            f.write(f"{{ {SECRET}")
        write = self.event("Write", {"file_path": os.path.join(self.root, "GLOSSARY.md"), "content": "x"})
        push = self.event(tool_input={"command": "git push"})
        for guard, event in (("stage", self.event()), ("run", self.event()), ("run", write), ("docs", write), ("git", push)):
            with self.subTest(guard=guard):
                where = "Unreadable at read-settings"
                self.assert_one_line(self.send(guard, event), guard, where, f"{path} can't be read as a JSON object")

    def test_an_internal_error_is_placed_but_its_message_is_left_out(self):
        self.put(test_resolve.LEGACY)
        named = os.path.join(self.top, SECRET)
        os.makedirs(named)
        for guard in PYTHON:
            with self.subTest(guard=guard):
                self.assert_one_line(self.send(guard, self.event(transcript_path=named)), guard,
                                     f"IsADirectoryError at {guard}-guard.py:")

    def test_a_broken_state_or_marker_file_lets_the_call_through_and_is_noted(self):
        self.put(test_resolve.LEGACY)
        for folder, name in ((self.runs, "7-implement.json"), (os.path.join(self.home, "run-sessions"), "s1.json")):
            os.makedirs(folder)
            with open(os.path.join(folder, name), "w") as f:
                json.dump([SECRET], f)
        self.assert_one_line(self.send("stage", self.event()), "stage", "NotAnObject at read-state")
        self.assert_one_line(self.send("run", self.event()), "run", "NotAnObject at read-marker")

    def test_a_state_or_marker_file_that_is_not_json_is_named_and_passed_over(self):
        self.put(test_resolve.LEGACY)
        self.assertEqual(self.send("run", self.event(tool_input={"command": "ls"})), [])
        for guard, folder, name, step in (("stage", self.runs, "7-implement.json", "read-state"),
                                          ("run", os.path.join(self.home, "run-sessions"), "s1.json", "read-marker")):
            with self.subTest(guard=guard):
                os.makedirs(folder)
                with open(os.path.join(folder, name), "w") as f:
                    f.write(f"{{ {SECRET}")
                self.assert_one_line(self.send(guard, self.event(tool_input={"command": "ls"})), guard,
                                     f"{name}: NotJson at {step}")

    def test_a_broken_state_file_does_not_hide_another_tickets_stage(self):
        self.put(test_resolve.LEGACY)
        os.makedirs(self.runs)
        with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
            f.write("{")
        with open(os.path.join(self.runs, "8-implement.json"), "w") as f:
            json.dump({"phase": "build", "sessions": ["s1"], "ended_sessions": ["s1"], "stay": []}, f)
        argv, env = jig_binary.guard(test_resolve.HOOKS, "stage-guard", self.env)
        r = subprocess.run(argv, input=self.event(), cwd=self.root, env=env, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(len(self.logged()), 1)

    def test_tool_input_of_the_wrong_shape_is_noted_by_the_guards_that_read_it(self):
        self.put(test_resolve.LEGACY)
        for guard, tool in (("run", "Bash"), ("docs", "Write"), ("git", "Bash"), ("outbound", "Bash"), ("comment", "Write")):
            with self.subTest(guard=guard):
                where = "WrongShape at read-call"
                self.assert_one_line(self.send(guard, self.event(tool, SECRET)), guard, where)

    def post(self, **checks):
        """Send a GitHub comment past these outbound checks: the decision, its reason and the lines logged."""
        folder = os.path.join(self.top, "checks")
        os.makedirs(folder, exist_ok=True)
        for name, code in checks.items():
            with open(os.path.join(folder, f"{name}.py"), "w") as f:
                f.write(code + "\n")
        before = len(self.logged())
        argv, env = jig_binary.guard(test_resolve.HOOKS, "outbound-guard.py",
                                     dict(self.env, OUTBOUND_CHECKS_DIR=folder))
        r = subprocess.run(argv, cwd=self.root,
                           input=self.event(tool_input={"command": f"gh pr comment 1 -b {SECRET}"}), text=True,
                           env=env, capture_output=True, check=True)
        out = json.loads(r.stdout)["hookSpecificOutput"]
        return out["permissionDecision"], out["permissionDecisionReason"], self.logged()[before:]

    def test_a_crashing_outbound_check_is_named_and_noted_and_the_rest_still_run(self):
        crashes = "def check(text):\n    raise ValueError(text)"
        warns = "def warn(text, cwd):\n    raise KeyError(text)"
        decision, reason, lines = self.post(a_crash=crashes, b_warn=warns, c_warn="def warn(text, cwd):\n    return ['Look.']")
        self.assertEqual(decision, "ask")
        self.assertIn("Look.", reason)
        self.assertIn("didn't run because they failed: a-crash, b-warn", reason)
        self.assertNotIn(SECRET, reason)
        self.assertEqual(len(lines), 2)
        self.assert_one_line(lines[:1], "outbound", "a-crash check: ValueError at outbound-runner.py:")
        self.assert_one_line(lines[1:], "outbound", "b-warn check: KeyError at outbound-runner.py:")
        denies = "def check(text):\n    return 'no'"
        self.assertEqual(self.post(d_deny=denies)[0], "deny")

    def test_an_outbound_check_that_crashes_still_asks_when_the_log_cannot_be_written(self):
        os.makedirs(self.log)
        self.assertEqual(self.post(crash="def check(text):\n    raise ValueError(text)")[0], "ask")

    def test_a_log_that_cannot_be_written_changes_nothing(self):
        os.makedirs(self.log)
        for guard in GUARDS:
            with self.subTest(guard=guard):
                self.assertEqual(self.send(guard, SECRET), [])

    def test_the_log_starts_again_once_it_is_large(self):
        os.makedirs(self.home)
        with open(self.log, "w") as f:
            f.write("old line\n" * 8000)
        self.send("stage", SECRET)
        self.assertEqual(len(self.logged()), 1)
        self.send("stage", SECRET)
        self.assertEqual(len(self.logged()), 2)


if __name__ == "__main__":
    unittest.main()
