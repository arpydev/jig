"""`jig guard <run|stage>`: the run and stage guards' answers from the program."""
import json
import os
import subprocess
import sys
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

    def test_a_guard_it_does_not_have_is_wrong_usage(self):
        self.assertEqual(self.guard("other", "{}").returncode, 2)


if __name__ == "__main__":
    unittest.main()
