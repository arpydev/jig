"""`jig guard outbound` and `comment`: the two guards that start Python."""
import json
import os
import shutil
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_resolve  # noqa: E402

setUpModule = test_resolve.setUpModule
HOOK = os.path.join(test_resolve.HOOKS, "jig-guard.sh")
CHECKS = {
    "a-deny.py": "def check(text):\n    return 'no secrets' if 'secret' in text else None\n",
    "b-warn.py": "def warn(text, cwd):\n    print('noise')\n    return ['Mind the area.']\n",
    "c-writes.py": "WRITES = [(r'^tracker post\\b', 'tracker post')]\n",
    "d-crash.py": "def check(text, cwd):\n    raise KeyError('boom')\n",
    "e-broken.py": "import no_such_module\n",
}
HANG = "import subprocess, time\ndef check(text):\n    subprocess.run(['sleep', '60'])\n"


def state_once_the_kill_lands(pid):
    deadline = time.monotonic() + 10
    while True:
        state = subprocess.run(["ps", "-o", "stat=", "-p", pid], capture_output=True, text=True).stdout.strip()[:1]
        if state in ("", "Z") or time.monotonic() > deadline:
            return state
        time.sleep(0.05)


class Started(test_resolve.Project):
    def setUp(self):
        super().setUp()
        jig_binary.built()
        self.put(test_resolve.LEGACY)
        self.checks = os.path.join(self.env["CLAUDE_HOME"], "checks")
        os.makedirs(self.checks)
        self.env["OUTBOUND_CHECKS_DIR"] = self.checks

    def pack(self, **more):
        for name, source in {**CHECKS, **more}.items():
            with open(os.path.join(self.checks, name), "w") as f:
                f.write(source)

    def ask(self, guard, tool, tool_input, hook=HOOK):
        event = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
                 "cwd": self.root, "session_id": "s1"}
        done = subprocess.run([jig_binary.BINARY, "guard", guard, "--hook", hook], input=json.dumps(event),
                              capture_output=True, text=True, env=self.env, check=True)
        said = json.loads(done.stdout or "{}").get("hookSpecificOutput", {})
        return said.get("permissionDecision"), said.get("permissionDecisionReason", "")

    def bash(self, command, **more):
        return self.ask("outbound", "Bash", {"command": command}, **more)

    def allow(self, guard):
        folder = os.path.join(self.env["CLAUDE_HOME"], "run-sessions")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "s1.json"), "w") as f:
            json.dump({"overrides": [{"guard": guard, "reason": "test"}]}, f)

    def test_a_pack_check_denies_a_write_and_an_override_lifts_it_into_an_ask(self):
        self.pack()
        decision, reason = self.bash("git push secret")
        self.assertEqual(decision, "deny")
        self.assertTrue(reason.startswith("outbound-guard: no secrets If this rule"), reason)
        self.allow("outbound-guard")
        decision, reason = self.bash("git push secret")
        self.assertEqual(decision, "ask")
        self.assertIn("this. Overridden once by the developer: a-deny (no secrets). Mind the area.", reason)

    def test_an_ask_carries_warnings_and_names_each_check_that_failed(self):
        self.pack()
        self.assertEqual(self.bash("git push"), ("ask", "outbound-guard: External write (git push). Approve only if "
                         "you asked for this. Mind the area. These checks didn't run because they failed: "
                         "e-broken, d-crash."))

    def test_a_write_only_a_pack_declares_asks(self):
        self.pack()
        self.assertIn("External write (tracker post)", self.bash("echo x && tracker post 1")[1])
        self.assertIn("External write (tracker post)", self.bash("tracker post 1 && git push")[1])
        self.assertIn("External write (git push)", self.bash("git push && tracker post 1")[1])
        self.assertEqual(self.bash("tracker read 1"), (None, ""))

    def test_a_hung_check_is_stopped_and_named_and_the_write_still_asks(self):
        self.pack(**{"f-hang.py": HANG})
        start = time.monotonic()
        decision, reason = self.bash("git push")
        self.assertLess(time.monotonic() - start, 9.5)
        self.assertEqual(decision, "ask")
        self.assertIn("f-hang", reason)

    def test_a_stopped_check_leaves_no_process_it_started_running(self):
        self.pack(**{"f-hang.py": "import subprocess\ndef check(text):\n"
                                  "    child = subprocess.Popen(['sleep', '60'])\n"
                                  "    open(__file__ + '.pid', 'w').write(str(child.pid))\n"
                                  "    child.wait()\n"})
        self.bash("git push")
        with open(os.path.join(self.checks, "f-hang.py.pid")) as f:
            child = f.read()
        self.assertIn(state_once_the_kill_lands(child), ("", "Z"))

    def test_a_command_asks_when_the_checks_stop_before_saying_whether_it_writes(self):
        self.pack(**{"f-hang.py": "import time\ntime.sleep(60)\n"})
        decision, reason = self.bash("tracker post 1")
        self.assertEqual(decision, "ask")
        self.assertIn("External write (not classified)", reason)
        self.assertIn("f-hang", reason)

    def test_a_command_asks_when_python_is_missing_and_a_check_declares_writes(self):
        self.pack()
        self.env["PATH"] = self.checks
        self.assertIn("External write (not classified)", self.bash("tracker post 1")[1])

    def test_a_write_asks_and_names_the_checks_when_python_is_missing(self):
        self.pack()
        self.env["PATH"] = self.checks
        decision, reason = self.bash("git push")
        self.assertEqual(decision, "ask")
        self.assertIn("a-deny, b-warn", reason)

    def test_a_write_asks_when_the_runner_prints_nonsense(self):
        self.pack()
        core = os.path.join(self.env["CLAUDE_HOME"], "core")
        os.makedirs(os.path.join(core, "hooks"))
        shutil.copy(HOOK, os.path.join(core, "hooks"))
        with open(os.path.join(core, "hooks", "outbound-runner.py"), "w") as f:
            f.write("print('nonsense')\n")
        decision, reason = self.bash("git push", hook=os.path.join(core, "hooks", "jig-guard.sh"))
        self.assertEqual(decision, "ask")
        self.assertIn("a-deny", reason)

    def test_a_write_through_any_atlassian_connector_asks(self):
        self.pack()
        decision, reason = self.ask("outbound", "mcp__my_atlassian__createJiraIssue", {"summary": "é"})
        self.assertEqual(decision, "ask")
        self.assertIn("External write (createJiraIssue)", reason)
        self.assertEqual(self.ask("outbound", "mcp__my_atlassian__getJiraIssue", {}), (None, ""))

    def test_the_pack_checks_judge_a_connector_write(self):
        self.pack()
        tool = "mcp__my_atlassian__createJiraIssue"
        decision, reason = self.ask("outbound", tool, {"summary": "secret"})
        self.assertEqual(decision, "deny")
        self.assertTrue(reason.startswith("outbound-guard: no secrets If this rule"), reason)
        decision, reason = self.ask("outbound", tool, {"summary": "plain"})
        self.assertEqual(decision, "ask")
        self.assertIn("Mind the area. These checks didn't run because they failed: e-broken, d-crash.", reason)

    def test_slow_git_and_a_hung_check_still_answer_inside_the_hook_limit(self):
        self.pack(**{"f-hang.py": HANG})
        slow = os.path.join(self.checks, "git")
        with open(slow, "w") as f:
            f.write(f'#!/bin/sh\nsleep 0.6\nexec {shutil.which("git")} "$@"\n')
        os.chmod(slow, 0o755)
        self.env["PATH"] = self.checks + os.pathsep + self.env["PATH"]
        start = time.monotonic()
        decision, reason = self.ask("call", "Bash", {"command": "git push"})
        self.assertLess(time.monotonic() - start, 9.5)
        self.assertEqual(decision, "deny")
        self.assertIn("git-guard: ", reason)

    def test_a_check_that_cannot_be_read_as_text_still_adds_its_write(self):
        with open(os.path.join(self.checks, "z.py"), "wb") as f:
            f.write(b"# coding: latin-1\n# \xe9\nWRITES = [(r'^tracker post', 'tracker post')]\n")
        self.assertIn("External write (tracker post)", self.bash("tracker post 1")[1])

    def test_a_write_with_a_label_that_is_not_text_still_asks(self):
        self.pack(**{"c-writes.py": "WRITES = [(r'^tracker post', 5)]\n"})
        self.assertIn("External write (5)", self.bash("tracker post 1")[1])

    def test_a_new_comment_is_denied_and_a_kept_one_is_not(self):
        path = os.path.join(self.root, "a.py")
        decision, reason = self.ask("comment", "Write", {"file_path": path, "content": "x = 1\r\n# hi\r\n"})
        self.assertEqual(decision, "deny")
        self.assertIn("this adds `# hi`.", reason)
        with open(path, "w") as f:
            f.write("# hi\n")
        self.assertEqual(self.ask("comment", "Write", {"file_path": path, "content": "# hi\ny = 2\n"}), (None, ""))


if __name__ == "__main__":
    unittest.main()
