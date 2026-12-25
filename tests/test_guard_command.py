"""`jig guard <run|stage>`: the run and stage guards' answers from the program."""
import json
import os
import pwd
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_resolve  # noqa: E402

setUpModule = test_resolve.setUpModule
SECRET = "SECRET-PROMPT"


class Command(test_resolve.Project):
    def setUp(self):
        super().setUp()
        self.put(test_resolve.LEGACY)
        self.marker = os.path.join(self.home, "run-sessions", "s1.json")
        self.overrides = os.path.join(self.top, "overrides.jsonl")
        self.env["JIG_OVERRIDES_LOG"] = self.overrides

    def guard(self, name, event, *flags):
        text = event if isinstance(event, str) else json.dumps(event)
        return subprocess.run([jig_binary.BINARY, "guard", name, *flags], input=text, cwd=self.root, env=self.env,
                              capture_output=True, text=True)

    def answer(self, name, event, *flags):
        r = self.guard(name, event, *flags)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        return json.loads(r.stdout or "{}")

    def tool(self, tool, tool_input, **more):
        return {"session_id": "s1", "cwd": self.root, "hook_event_name": "PreToolUse", "tool_name": tool,
                "tool_input": tool_input, **more}

    def write(self, *parts):
        return self.tool("Write", {"file_path": os.path.join(self.root, *parts)})

    def prompt(self, text):
        return {"session_id": "s1", "cwd": self.root, "hook_event_name": "UserPromptSubmit", "prompt": text}

    def reason(self, out):
        return out.get("hookSpecificOutput", {}).get("permissionDecisionReason", "")

    def logged(self):
        path = os.path.join(self.home, "guard-errors.log")
        if not os.path.isfile(path):
            return ""
        with open(path) as f:
            return f.read()

    def test_a_new_file_in_a_new_folder_needs_a_run(self):
        self.assertIn("run-guard: a code change", self.reason(self.answer("run", self.write("new", "deeper", "a.py"))))

    def test_a_key_pattern_it_cannot_read_is_reported_on_each_prompt_and_grill(self):
        self.put(test_resolve.LEGACY, tracker={"kind": "jira", "keyPattern": "ABC-(?=[0-9])[0-9]+"})
        grill = self.tool("Skill", {"skill": "grilling", "args": "ABC-3"})
        for event in (self.prompt(f"{SECRET} ABC-3"), grill):
            with self.subTest(event=event["hook_event_name"]):
                self.assertIn("tracker.keyPattern", self.answer("run", event)["systemMessage"])
        self.assertEqual(self.logged().count("run-guard gave no answer: BadPattern at read-pattern"), 2)
        self.assertNotIn(SECRET, self.logged())

    def test_one_typed_override_lifts_one_deny_and_is_logged(self):
        self.answer("run", self.prompt("override run-guard a one-line fix"))
        self.assertEqual(self.answer("run", self.write("a.py")), {})
        with open(self.overrides) as f:
            entry = json.loads(f.read())
        self.assertEqual((entry["guard"], entry["rule"], entry["reason"], entry["session"]),
                         ("run-guard", "code-change-needs-run", "a one-line fix", "s1"))
        self.assertTrue(entry["command"].endswith("a.py"))
        self.assertRegex(entry["date"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")
        self.assertIn("`override run-guard <reason>`", self.reason(self.answer("run", self.write("a.py"))))

    def test_judge_names_the_rule_and_spends_nothing(self):
        self.answer("run", self.prompt("override run-guard a one-line fix"))
        for _ in range(2):
            out = self.answer("run", self.write("a.py"), "--judge")
            self.assertEqual(out["rule"], "code-change-needs-run")
            self.assertTrue(out["reason"].startswith("run-guard: a code change"))
            self.assertIn("override run-guard", out["note"])
        self.assertFalse(os.path.exists(self.overrides))

    def test_judge_says_nothing_to_deny(self):
        self.assertEqual(self.answer("stage", self.tool("Bash", {"command": "ls"}), "--judge"), {})

    def test_judge_fails_where_the_hook_lets_the_call_go_ahead(self):
        for name, event in (("run", f"{SECRET} {{"), ("run", self.tool("Bash", SECRET)), ("stage", "[]")):
            with self.subTest(event=event):
                self.assertEqual(self.answer(name, event), {})
                r = self.guard(name, event, "--judge")
                self.assertEqual((r.returncode, r.stdout), (1, ""))
                self.assertNotIn(SECRET, r.stderr)
        self.assertIn("run-guard gave no answer: Malformed at read-event: the event isn't JSON", self.logged())
        self.assertIn("stage-guard gave no answer: Malformed at read-event", self.logged())
        self.assertNotIn(SECRET, self.logged())

    def test_the_core_beside_the_hook_that_asks_is_exempt(self):
        hook = os.path.join(self.root, "hooks", "guard.sh")
        del self.env["WORKFLOW_CORE"]
        self.assertEqual(self.answer("run", self.write("a.py"), "--hook", hook), {})
        self.assertIn("run-guard", self.reason(self.answer("run", self.write("a.py"))))

    def denied(self, event, **env):
        r = subprocess.run([jig_binary.BINARY, "guard", "run"], input=event if isinstance(event, bytes) else
                           json.dumps(event).encode(), cwd=self.root, env=dict(self.env, **env), capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return b'"deny"' in r.stdout

    def test_an_event_python_could_read_is_still_judged(self):
        text = json.dumps(self.tool("Write", {"file_path": os.path.join(self.root, "a.py"), "content": "HERE"}))
        for name, value in (("half a surrogate pair", '"\\ud83d"'), ("not a number", "[NaN, -Infinity]"),
                            ("deep nesting", "[" * 200 + "]" * 200), ("not UTF-8", '"\udcff"')):
            with self.subTest(name):
                self.assertTrue(self.denied(text.replace('"HERE"', value).encode("utf-8", "surrogateescape")))

    def test_an_empty_tool_input_of_any_type_is_judged(self):
        for empty in ("", [], False, 0, None):
            with self.subTest(empty=empty):
                self.assertTrue(self.denied(self.tool("Write", empty)))

    def test_half_a_surrogate_pair_in_saved_state_loses_nothing(self):
        os.makedirs(os.path.dirname(self.marker), exist_ok=True)
        with open(self.marker, "w") as f:
            json.dump({"overrides": [{"guard": "run-guard", "reason": "caf\udce9"}]}, f)
        self.answer("run", self.prompt("override docs-guard why"))
        self.assertFalse(self.denied(self.write("a.py")))
        runs = os.path.join(self.settings["runData"], "runs")
        os.makedirs(runs)
        with open(os.path.join(runs, "7-implement.json"), "w") as f:
            json.dump({"sessions": ["s1"], "ended_sessions": ["s1"], "done": ["caf\udce9"], "phase": "build"}, f)
        push = self.tool("Bash", {"command": "ls"})
        self.assertIn("stage is over", self.reason(self.answer("stage", push)))
        r = subprocess.run([jig_binary.BINARY, "ended", "7"], cwd=self.root, env=self.env, capture_output=True,
                           text=True)
        self.assertEqual((r.returncode, r.stdout), (0, "s1\n"), r.stderr)

    def test_an_empty_tmpdir_exempts_no_worktree_outside_temp(self):
        target = os.path.join(jig_binary.CORE, "target")
        with tempfile.TemporaryDirectory(dir=target) as outside:
            linked = os.path.join(outside, "linked")
            git = ["git", "-C", self.root, "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
            subprocess.run([*git, "commit", "-qm", "x", "--allow-empty"], check=True, env=self.env)
            subprocess.run([*git, "worktree", "add", "-q", "--detach", linked], check=True, env=self.env)
            event = self.tool("Write", {"file_path": os.path.join(linked, "a.py")}, cwd=linked)
            self.assertTrue(self.denied(event, TMPDIR=""))

    def test_a_commit_after_cd_to_a_named_home_is_seen(self):
        user = pwd.getpwuid(os.getuid()).pw_name
        rest = os.path.relpath(self.root, os.path.expanduser(f"~{user}"))
        command = f"cd ~{user}/{rest.replace(' ', chr(92) + ' ')} && git commit -m x"
        self.assertTrue(self.denied(self.tool("Bash", {"command": command}, cwd=self.top), HOME=self.top))

    def test_a_typed_override_of_a_protected_check_is_not_kept(self):
        self.answer("run", self.prompt("override nhs-number why"))
        self.assertFalse(os.path.exists(self.marker))

    def test_keys_from_each_prompt_add_up(self):
        self.put(test_resolve.LEGACY, tracker={"kind": "jira", "keyPattern": "ABC-[0-9]+"})
        for key in ("ABC-1", "ABC-2"):
            self.answer("run", self.prompt(key))
        with open(self.marker) as f:
            self.assertEqual(json.load(f)["keys"], ["ABC-1", "ABC-2"])

    def test_a_rule_overridden_before_says_how_often(self):
        with open(self.overrides, "w") as f:
            f.write(json.dumps({"guard": "run-guard", "rule": "code-change-needs-run"}) * 1 + "\n")
            f.write(json.dumps({"guard": "run-guard", "rule": "code-change-needs-run"}) + "\n")
        self.assertIn("overridden 2 times already", self.reason(self.answer("run", self.write("a.py"))))

    def test_a_session_id_that_is_a_path_names_no_file(self):
        event = dict(self.prompt("override run-guard why"), session_id="../escaped")
        self.answer("run", event)
        self.assertFalse(os.path.exists(os.path.join(self.home, "escaped.json")))

    def test_a_guard_it_does_not_have_is_wrong_usage(self):
        self.assertEqual(self.guard("other", "{}").returncode, 2)


if __name__ == "__main__":
    unittest.main()
