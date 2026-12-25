"""The launcher hooks.json registers for the run and stage guards: what it does when `jig` can't answer."""
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_resolve  # noqa: E402

sys.path.insert(0, os.path.join(jig_binary.CORE, "scripts"))
import doctor  # noqa: E402

setUpModule = test_resolve.setUpModule
BROKEN = {"missing": None, "old": "#!/bin/sh\necho 'usage: jig <command>' >&2\nexit 2\n",
          "crashing": "#!/bin/sh\necho partial\necho SECRET-PROMPT >&2\nexit 101\n", "empty": ""}


def registered():
    """(event, command) of each entry that runs the launcher."""
    with open(os.path.join(test_resolve.HOOKS, "hooks.json")) as f:
        entries = json.load(f)["entries"]
    return [(e["event"], e["command"]) for e in entries if "jig-guard.sh" in e["command"]]


class Launcher(test_resolve.Project):
    def setUp(self):
        super().setUp()
        self.put(test_resolve.LEGACY)
        self.bin = os.path.join(self.top, "bin")
        os.makedirs(self.bin)
        self.env["JIG_BIN_DIR"] = self.bin

    def install(self, kind):
        path = os.path.join(self.bin, "jig")
        if os.path.exists(path):
            os.remove(path)
        if BROKEN[kind] is not None:
            with open(path, "w") as f:
                f.write(BROKEN[kind])
            os.chmod(path, 0o755)

    def fire(self, event, command):
        payload = {"session_id": "s1", "cwd": self.root, "hook_event_name": event}
        payload.update({"prompt": "SECRET-PROMPT"} if event == "UserPromptSubmit" else
                       {"tool_name": "Write", "tool_input": {"file_path": os.path.join(self.root, "a.py")}})
        command = command.replace("{hooks}", f"'{test_resolve.HOOKS}'")
        return subprocess.run(["sh", "-c", command], input=json.dumps(payload), cwd=self.root, env=self.env,
                              capture_output=True, text=True)

    def logged(self):
        path = os.path.join(self.home, "guard-errors.log")
        if not os.path.isfile(path):
            return []
        with open(path) as f:
            return f.read().splitlines()

    def test_the_run_guard_has_two_entries_and_the_stage_guard_one(self):
        found = [(event, command.split()[2]) for event, command in registered()]
        self.assertEqual(sorted(found), [("PreToolUse", "run"), ("PreToolUse", "stage"), ("UserPromptSubmit", "run")])

    def test_a_missing_old_or_crashing_jig_is_logged_and_never_blocks(self):
        for kind, words in (("missing", "Missing"), ("old", "TooOld"), ("crashing", "Crashed"),
                            ("empty", "Missing")):
            self.install(kind)
            for event, command in registered():
                with self.subTest(jig=kind, event=event, command=command):
                    before = len(self.logged())
                    r = self.fire(event, command)
                    self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
                    lines = self.logged()[before:]
                    self.assertEqual(len(lines), 1, lines)
                    guard = command.split()[2]
                    self.assertIn(f" {guard}-guard gave no answer: {words} at run-jig", lines[0])
                    self.assertNotIn("SECRET-PROMPT", lines[0])
                    out = json.loads(r.stdout or "{}")
                    self.assertEqual(sorted(out), ["systemMessage"] if kind == "crashing" or event == "UserPromptSubmit"
                                     else [])
                    if out:
                        self.assertIn("`jig`", out["systemMessage"])

    def test_doctor_names_a_missing_old_or_crashing_jig(self):
        for kind, words in (("missing", "no jig program runs"), ("old", "too old"), ("crashing", "crashed (exit 101)"),
                            ("empty", "no jig program runs")):
            with self.subTest(jig=kind):
                self.install(kind)
                with mock.patch.dict(os.environ, JIG_BIN_DIR=self.bin):
                    problems, _ = doctor.check_program()
                self.assertIn(words, problems[0])
                self.assertIn("update.sh or install.sh", problems[0])
                self.assertNotIn("cargo build", problems[0])
        with mock.patch.dict(os.environ, JIG_BIN_DIR=jig_binary.FOLDER):
            self.assertEqual(doctor.check_program(), ([], []))

    def test_the_log_starts_again_once_it_is_large_and_one_it_cannot_write_changes_nothing(self):
        self.install("missing")
        os.makedirs(self.home)
        log = os.path.join(self.home, "guard-errors.log")
        with open(log, "w") as f:
            f.write("old line\n" * 8000)
        event, command = registered()[0]
        self.fire(event, command)
        self.assertEqual(len(self.logged()), 1)
        os.remove(log)
        os.makedirs(log)
        r = self.fire(event, command)
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_the_launcher_the_skills_and_jig_agree_on_the_number_needed(self):
        number = {}
        for name, pattern in (("hooks/jig-guard.sh", r"--needs (\d+) "), ("src/cli/mod.rs", r"SKILLS_MAY_NEED: u32 = (\d+)"),
                              ("skills/implement-spec/scripts/jig.py", r'^NEEDS = "(\d+)"')):
            with open(os.path.join(jig_binary.CORE, name)) as f:
                number[name], = re.findall(pattern, f.read(), re.M)
        self.assertEqual(len(set(number.values())), 1, number)

    def fire_launcher(self, hooks, script='exec sh "$0" run', cwd=None):
        self.env["JIG_BIN_DIR"] = jig_binary.FOLDER
        payload = {"session_id": "s1", "cwd": self.root, "tool_name": "Write",
                   "tool_input": {"file_path": os.path.join(self.root, "a.py")}}
        return subprocess.run(["sh", "-c", script, os.path.join(hooks, "jig-guard.sh")], input=json.dumps(payload),
                              cwd=cwd or self.root, env=self.env, capture_output=True, text=True)

    def test_the_core_the_launcher_sits_in_is_exempt(self):
        hooks = os.path.join(self.root, "hooks")
        os.makedirs(hooks)
        shutil.copy2(os.path.join(test_resolve.HOOKS, "jig-guard.sh"), hooks)
        del self.env["WORKFLOW_CORE"]
        r = self.fire_launcher(hooks)
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)

    def test_a_deleted_working_folder_still_gets_the_guard(self):
        gone = os.path.join(self.top, "gone")
        os.makedirs(gone)
        r = self.fire_launcher(test_resolve.HOOKS, 'rmdir "$PWD" && exec sh "$0" run', cwd=gone)
        self.assertIn('"deny"', r.stdout, r.stderr)

    def test_a_guard_needs_no_program_on_the_path_but_jig(self):
        self.env.update(JIG_BIN_DIR=jig_binary.FOLDER, PATH="")
        shell = shutil.which("sh")
        payload = {"session_id": "s1", "cwd": self.root, "tool_name": "Write",
                   "tool_input": {"file_path": os.path.join(self.root, "a.py")}}
        r = subprocess.run([shell, os.path.join(test_resolve.HOOKS, "jig-guard.sh"), "run"], input=json.dumps(payload),
                           env=self.env, capture_output=True, text=True)
        self.assertIn('"deny"', r.stdout, r.stderr)


if __name__ == "__main__":
    unittest.main()
