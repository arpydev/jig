"""Tests for hooks/resolve.py's rules, through the commands and guards that follow them.

Every folder name here holds a space, so each test also covers paths with spaces."""
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402

CORE, setUpModule = jig_binary.CORE, jig_binary.setUpModule
HOOKS = os.path.join(CORE, "hooks")
SKILLS = os.path.join(CORE, "skills")
STAGE = os.path.join(SKILLS, "implement", "scripts", "stage.py")
DRIVE = os.path.join(SKILLS, "implement-spec", "scripts", "drive.py")
SETTINGS_PY, CHECKS_PY, DETECT_PY = (os.path.join(SKILLS, "setup-workflow", "scripts", name)
                                     for name in ("settings.py", "checks.py", "detect.py"))
SESSION_VARS = ("JIG_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID")
LEGACY, NEUTRAL = ".claude/workflow.json", ".jig/workflow.json"


class Project(unittest.TestCase):
    """A repository with a linked worktree and a custom Claude home, and helpers to run Jig in them."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = os.path.realpath(tmp.name)
        self.root = os.path.join(self.top, "my shop")
        self.linked = os.path.join(self.top, "linked tree")
        self.home = os.path.join(self.top, "claude home")
        self.runs = os.path.join(self.top, "run data", "runs")
        self.settings = {"version": 1, "committed": True, "tracker": {"kind": "github"}, "checks": "true",
                         "docs": {"glossary": os.path.join(self.top, "docs", "GLOSSARY.md"), "adr": "docs/adr"},
                         "runData": os.path.join(self.top, "run data"), "verifySkill": "verify-shop"}
        self.env = {k: v for k, v in os.environ.items() if k not in SESSION_VARS}
        self.env.update(HOME=self.top, CLAUDE_HOME=self.home, CLAUDECODE="1", TMPDIR=os.path.join(self.top, "tmp"),
                        JIG_BIN_DIR=jig_binary.FOLDER,
                        WORKFLOW_CORE=os.path.join(self.top, "no core"), JIG_RUNS_ROOT=os.path.join(self.top, "none"),
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        os.makedirs(self.env["TMPDIR"])
        self.git("init", "-q", "-b", "main", self.root, cwd=self.top)
        self.git("commit", "-q", "--allow-empty", "-m", "init")
        self.git("worktree", "add", "-q", self.linked, "-b", "work")

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.root, env=self.env, check=True, capture_output=True,
                              text=True).stdout

    def put(self, layout, base=None, **changes):
        path = os.path.join(base or self.root, layout)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump(dict(self.settings, **changes), f)
        return path

    def run_py(self, script, *args, cwd=None, **env):
        return subprocess.run([sys.executable, script, *args], cwd=cwd or self.root, env=dict(self.env, **env),
                              capture_output=True, text=True, stdin=subprocess.DEVNULL)

    def ok(self, script, *args, cwd=None, **env):
        r = self.run_py(script, *args, cwd=cwd, **env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def jig(self, *args, cwd=None, **env):
        r = subprocess.run([jig_binary.BINARY, *args], cwd=cwd or self.root, capture_output=True, text=True,
                           env={**self.env, "JIG_SKILLS": SKILLS, **env}, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def refused(self, script, *args, cwd=None, **env):
        r = self.run_py(script, *args, cwd=cwd, **env)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        return r.stdout + r.stderr

    def hook(self, name, tool, tool_input, session="s1", cwd=None, **more):
        """(decision, reason, warning) of a guard's answer; None for each part it leaves out."""
        payload = {"session_id": session, "cwd": cwd or self.root, "tool_name": tool, "tool_input": tool_input, **more}
        r = subprocess.run([sys.executable, "-I", os.path.join(HOOKS, name)], input=json.dumps(payload), env=self.env,
                           capture_output=True, text=True, check=True)
        self.assertEqual(r.stderr, "")
        out = json.loads(r.stdout or "{}")
        decision = out.get("hookSpecificOutput", {})
        return decision.get("permissionDecision"), decision.get("permissionDecisionReason"), out.get("systemMessage")

    def edit(self, session="s1", cwd=None):
        return self.hook("run-guard.py", "Write", {"file_path": os.path.join(cwd or self.root, "a.py")}, session, cwd)

    def state(self, name):
        with open(os.path.join(self.runs, name)) as f:
            return json.load(f)

    def start_spec(self, *args, **env):
        tickets = os.path.join(self.top, "tickets.json")
        with open(tickets, "w") as f:
            json.dump([{"id": "1", "title": "Model", "blockedBy": [], "touches": ["src"]}], f)
        return self.ok(DRIVE, "start", "spec", "--tickets", tickets, "--base", "main", *args, **env)


class SessionIdentity(Project):
    CASES = [("explicit", ("--session", "explicit"), {"JIG_SESSION_ID": "jig", "CLAUDE_CODE_SESSION_ID": "claude"}),
             ("jig", (), {"JIG_SESSION_ID": "jig", "CLAUDE_CODE_SESSION_ID": "claude"}),
             ("claude", (), {"JIG_SESSION_ID": "", "CLAUDE_CODE_SESSION_ID": "claude"})]

    def setUp(self):
        super().setUp()
        self.put(LEGACY)

    def test_a_ticket_run_records_the_first_session_id_set_and_the_run_guard_knows_it(self):
        for session, args, env in self.CASES:
            with self.subTest(session=session):
                self.assertEqual(self.edit(session)[0], "deny")
                self.ok(STAGE, "start", session + "-run", *args, **env)
                self.assertEqual(self.state(f"{session}-run-implement.json")["sessions"], [session])
                self.assertIsNone(self.edit(session)[0])

    def test_a_spec_run_records_and_resumes_with_the_same_order(self):
        self.start_spec("--session", "first", JIG_SESSION_ID="jig", CLAUDE_CODE_SESSION_ID="claude")
        self.assertEqual(self.state("spec-state.json")["sessions"], ["first"])
        self.assertIsNone(self.edit("first")[0])
        for session, args, env in self.CASES:
            with self.subTest(session=session):
                self.assertEqual(self.edit(session)[0], "deny")
                self.ok(DRIVE, "join", "spec", *args, **env)
                self.assertIn(session, self.state("spec-state.json")["sessions"])
                self.assertIsNone(self.edit(session)[0])

    def test_a_ticket_run_ended_from_a_terminal_locks_that_session(self):
        self.ok(STAGE, "start", "7", JIG_SESSION_ID="terminal")
        state = dict(self.state("7-implement.json"), ended_sessions=["terminal"])
        with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
            json.dump(state, f)
        self.assertEqual(self.hook("stage-guard.py", "Bash", {"command": "ls"}, "terminal")[0], "deny")
        self.assertIsNone(self.hook("stage-guard.py", "Bash", {"command": "ls"}, "other")[0])

    def test_a_session_id_that_cannot_name_a_marker_is_refused(self):
        self.start_spec()
        for script, args in ((STAGE, ("start", "7")), (DRIVE, ("join", "spec"))):
            for bad in ("", "../escape"):
                with self.subTest(script=os.path.basename(script), bad=bad):
                    out = self.refused(script, *args, "--session", bad, CLAUDE_CODE_SESSION_ID="claude")
                    self.assertIn("--session", out)
            self.assertIn("JIG_SESSION_ID", self.refused(script, *args, JIG_SESSION_ID="a/b"))
        self.assertFalse(os.path.exists(os.path.join(self.home, "escape.json")))

    def test_a_ticket_run_without_any_session_id_names_the_ways_to_give_one(self):
        out = self.refused(STAGE, "start", "7")
        for way in ("--session", "JIG_SESSION_ID", "CLAUDE_CODE_SESSION_ID"):
            self.assertIn(way, out)

    def test_a_red_command_keeps_its_own_session_flag(self):
        self.start_spec("--session", "s1")
        self.jig("claim", "spec", "1", JIG_SESSION_ID="s1")
        script = os.path.join(self.top, "echo args.py")
        with open(script, "w") as f:
            f.write("import sys\nprint(sys.argv[1:])\nsys.exit(1)\n")
        self.ok(DRIVE, "red", "spec", "1", "--", sys.executable, script, "--session", "theirs", JIG_SESSION_ID="s2")
        self.assertEqual(self.state("spec-state.json")["sessions"], ["s1", "s2"])
        out = self.refused(DRIVE, "red", "spec", "1", sys.executable, script, "--session", "theirs")
        self.assertIn("drive.py red <spec> <ticket> -- <test command>", out)
        self.assertEqual(self.state("spec-state.json")["sessions"], ["s1", "s2"])


class CommandSettings(Project):
    def test_either_layout_is_read_from_the_main_checkout_in_a_linked_worktree_too(self):
        self.put(LEGACY, self.linked, checks="exit 9")
        self.put(NEUTRAL, self.linked, checks="exit 9")
        for layout in (LEGACY, NEUTRAL):
            path = self.put(layout)
            for number, cwd in enumerate((self.root, self.linked)):
                with self.subTest(layout=layout, cwd=cwd):
                    self.assertEqual(self.ok(SETTINGS_PY, "path", cwd=cwd).strip(), path)
                    self.assertEqual(self.ok(SETTINGS_PY, "get", "checks", cwd=cwd).strip(), "true")
                    self.assertTrue(json.loads(self.ok(DETECT_PY, cwd=cwd))["settingsExists"])
                    self.ok(CHECKS_PY, cwd=cwd)
                    ticket = f"{layout.split('/')[0][1:]}-{number}"
                    self.ok(STAGE, "start", ticket, "--session", "s1", cwd=cwd)
                    self.assertEqual(self.state(f"{ticket}-implement.json")["sessions"], ["s1"])
            os.remove(path)
        self.assertFalse(json.loads(self.ok(DETECT_PY))["settingsExists"])

    def test_a_spec_run_works_from_the_neutral_layout(self):
        self.put(NEUTRAL)
        self.start_spec("--session", "s1")
        self.assertIn("start 1", self.jig("next", "spec", JIG_SESSION_ID="s1", cwd=self.linked))

    def test_identical_files_are_no_conflict_and_a_saved_setting_reaches_both(self):
        paths = [self.put(LEGACY), self.put(NEUTRAL)]
        with open(paths[1], "w") as f:
            json.dump(dict(reversed(self.settings.items())), f, indent=4)
        self.assertEqual(self.ok(SETTINGS_PY, "check").strip(), "ok")
        self.ok(SETTINGS_PY, "set", "ast.python", "libcst")
        for path in paths:
            with open(path) as f:
                self.assertEqual(json.load(f)["ast"], {"python": "libcst"})
        self.assertEqual(self.ok(SETTINGS_PY, "get", "ast.python").strip(), "libcst")

    def test_every_command_stops_on_a_conflict_and_shows_each_difference(self):
        self.put(LEGACY, checks="make old", docs=dict(self.settings["docs"], adr="old/adr"), implementers=2)
        self.put(NEUTRAL, checks="make new", docs=dict(self.settings["docs"], adr="new/adr"), version=True)
        tickets = os.path.join(self.top, "none.json")
        for command in ((SETTINGS_PY, "path"), (SETTINGS_PY, "get", "checks"), (SETTINGS_PY, "check"),
                        (SETTINGS_PY, "steps", "grill"), (SETTINGS_PY, "model", "merger"),
                        (SETTINGS_PY, "set", "checks", "x"), (CHECKS_PY,), (STAGE, "start", "7", "--session", "s1"),
                        (DRIVE, "start", "spec", "--tickets", tickets, "--base", "main")):
            for cwd in (self.root, self.linked):
                with self.subTest(command=command[1:], cwd=cwd):
                    out = self.refused(*command, cwd=cwd)
                    for shown in ('- checks: .claude has "make old", .jig has "make new"',
                                  '- docs.adr: .claude has "old/adr", .jig has "new/adr"',
                                  "- implementers: only .claude has it (2)", "- version: .claude has 1, .jig has true"):
                        self.assertIn(shown, out)
                    self.assertNotIn("glossary", out)
        self.assertFalse(os.path.exists(self.runs))

    def test_a_file_that_is_not_json_conflicts_with_one_that_is(self):
        self.put(LEGACY)
        with open(self.put(NEUTRAL), "w") as f:
            f.write("{")
        self.assertIn(".jig/workflow.json can't be read as a JSON object", self.refused(SETTINGS_PY, "get", "checks"))

    def test_private_neutral_settings_are_hidden_from_git(self):
        self.put(NEUTRAL, committed=False)
        self.assertIn(".jig/", self.git("status", "--porcelain"))
        self.ok(SETTINGS_PY, "exclude")
        self.assertNotIn(".jig/", self.git("status", "--porcelain"))


class GuardSettings(Project):
    """Each guard that reads the settings, on a call only the right settings make it deny."""
    HARMLESS = {"runData": "elsewhere", "docs": {"glossary": "GLOSSARY.md", "adr": "docs/adr"}, "checks": ""}

    def setUp(self):
        super().setUp()
        os.makedirs(self.runs)
        with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
            json.dump({"sessions": ["over"], "ended_sessions": ["over"], "phase": "build"}, f)

    def answers(self, cwd=None):
        cwd = cwd or self.root
        return {"stage": self.hook("stage-guard.py", "Bash", {"command": "ls"}, "over", cwd),
                "run": self.edit(cwd=cwd),
                "docs": self.hook("docs-guard.py", "Write", {"file_path": os.path.join(cwd, "GLOSSARY.md")}, cwd=cwd),
                "git": self.hook("git-guard.py", "Bash", {"command": "git push"}, cwd=cwd)}

    def assert_guarded(self, cwd=None):
        """Every guard denies; returns their warnings."""
        answers = self.answers(cwd)
        self.assertEqual({k: a[0] for k, a in answers.items()}, dict.fromkeys(answers, "deny"))
        return {a[2] for a in answers.values()}

    def test_every_guard_follows_either_layout_from_main_and_linked_worktrees(self):
        self.assertEqual({a[0] for a in self.answers().values()}, {None})
        for layout in (LEGACY, NEUTRAL):
            self.put(layout, self.linked, **self.HARMLESS)
        for layout in (LEGACY, NEUTRAL):
            path = self.put(layout)
            for cwd in (self.root, self.linked):
                with self.subTest(layout=layout, cwd=cwd):
                    self.assertEqual(self.assert_guarded(cwd), {None})
            os.remove(path)

    def test_identical_files_guard_without_a_warning(self):
        self.put(LEGACY)
        self.put(NEUTRAL)
        self.assertEqual(self.assert_guarded(), {None})

    def test_on_a_conflict_every_guard_uses_the_claude_file_and_warns(self):
        self.put(LEGACY)
        self.put(NEUTRAL, **self.HARMLESS)
        for cwd in (self.root, self.linked):
            with self.subTest(cwd=cwd):
                warnings = self.assert_guarded(cwd)
                self.assertEqual(len(warnings), 1)
                self.assertRegex(warnings.pop(), r'(?s)Using \.claude/workflow\.json.*- checks: \.claude has "true", \.jig has ""')

    def test_a_conflict_warns_on_calls_a_guard_allows_and_on_prompts(self):
        self.put(LEGACY, **self.HARMLESS)
        self.put(NEUTRAL)
        answers = self.answers()
        for guard in ("stage", "docs", "git"):
            with self.subTest(guard=guard):
                self.assertIsNone(answers[guard][0])
                self.assertIn("workflow.json", answers[guard][2] or "")
        prompt = self.hook("run-guard.py", "", {}, hook_event_name="UserPromptSubmit", prompt="hello")
        self.assertIn("workflow.json", prompt[2] or "")

    def test_an_unreadable_claude_file_beside_a_good_neutral_one_keeps_every_guard_on(self):
        self.put(NEUTRAL)
        for broken in ("{", "[]"):
            with open(self.put(LEGACY), "w") as f:
                f.write(broken)
            with self.subTest(broken=broken):
                warnings = self.assert_guarded()
                self.assertIn("Using .jig/workflow.json", warnings.pop() or "")

    def test_a_guard_linked_before_the_resolver_existed_still_guards(self):
        self.put(LEGACY)
        hooks = os.path.join(self.home, "hooks")
        os.makedirs(hooks)
        for name in ("stage-guard.py", "run-guard.py", "docs-guard.py", "git-guard.py"):
            os.symlink(os.path.join(HOOKS, name), os.path.join(hooks, name))
        with mock.patch(f"{__name__}.HOOKS", hooks):
            self.assert_guarded()

    def test_the_stage_guard_starts_no_subprocess(self):
        self.put(LEGACY)
        self.put(NEUTRAL, **self.HARMLESS)
        script = os.path.join(self.top, "no children.py")
        with open(script, "w") as f:
            f.write("import runpy, sys\n"
                    "def refuse(event, args):\n"
                    "    if event in ('subprocess.Popen', 'os.fork', 'os.forkpty', 'os.exec', 'os.posix_spawn', 'os.system'):\n"
                    "        sys.stderr.write(event)\n"
                    "sys.addaudithook(refuse)\n"
                    f"runpy.run_path({os.path.join(HOOKS, 'stage-guard.py')!r}, run_name='__main__')\n")
        payload = {"session_id": "over", "cwd": self.linked, "tool_name": "Bash", "tool_input": {"command": "ls"}}
        r = subprocess.run([sys.executable, "-I", script], input=json.dumps(payload), env=self.env, capture_output=True, text=True)
        self.assertEqual(r.stderr, "")
        self.assertIn('"deny"', r.stdout)


class ClaudeHome(Project):
    """Generated commands and transcript paths follow a custom Claude home."""

    def setUp(self):
        super().setUp()
        self.put(LEGACY)
        os.makedirs(self.home)
        os.symlink(SKILLS, os.path.join(self.home, "skills"))

    def generated(self, text, script):
        """The one backticked command in text that runs script."""
        found = [c for c in re.findall(r"`(python3 [^`]*)`", text) if script in c]
        self.assertTrue(found, text)
        return found[0]

    def sh(self, command, **env):
        r = subprocess.run(["sh", "-c", command], cwd=self.root, env=dict(self.env, **env), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, f"{command}\n{r.stdout}{r.stderr}")
        return r.stdout

    def test_the_spec_brief_runs_as_printed_from_a_custom_or_default_home(self):
        self.start_spec("--session", "s1")
        command = self.generated(self.jig("brief", "spec"), "drive.py")
        self.assertIn(self.home, command)
        self.assertIn("session s2 is in run spec", self.sh(command, CLAUDE_CODE_SESSION_ID="s2"))
        self.assertIn(os.path.join(self.home, "projects"), self.read("spec-agents.md"))
        os.rename(self.home, os.path.join(self.top, ".claude"))
        self.env.pop("CLAUDE_HOME")
        command = self.generated(self.jig("brief", "spec"), "drive.py")
        self.assertEqual(command, "python3 ~/.claude/skills/implement-spec/scripts/drive.py join spec")
        self.sh(command, CLAUDE_CODE_SESSION_ID="s3")
        self.assertIn("`~/.claude/projects/", self.read("spec-agents.md"))

    def read(self, name):
        with open(os.path.join(self.runs, name)) as f:
            return f.read()

    def test_the_ticket_brief_runs_as_printed_from_a_custom_home(self):
        installed = os.path.join(self.home, "skills", "implement", "scripts", "stage.py")
        self.ok(installed, "start", "7", "--session", "s1")
        with open(os.path.join(self.runs, "7-handoff.md"), "w") as f:
            f.write("# 7 handoff: next is grill\n\n## Decisions\n\n## Open questions\n")
        command = self.generated(self.jig("advance", "7", "--check", JIG_SESSION_ID="s1",
                                          JIG_SKILLS=os.path.join(self.home, "skills")), "stage.py")
        self.assertIn(self.home, command)
        self.assertIn("grill phase", self.sh(command, JIG_SESSION_ID="s2"))

    def test_guard_messages_name_commands_that_exist(self):
        os.makedirs(self.runs)
        with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
            json.dump({"sessions": ["over"], "ended_sessions": ["over"], "phase": "build"}, f)
        over = self.hook("stage-guard.py", "Bash", {"command": "ls"}, "over")
        self.assertIn("`~/.jig/bin/jig advance 7 --check`", over[1])
        for script, answer in (("stage.py", self.edit()), ("drive.py", self.edit()),
                               ("checks.py", self.hook("git-guard.py", "Bash", {"command": "git push"}))):
            with self.subTest(script=script):
                path = shlex.split(self.generated(answer[1], script))[1]
                self.assertEqual(os.path.commonpath([path, self.home]), self.home)
                self.assertTrue(os.path.isfile(path), path)

    def test_a_session_id_finds_its_transcript_in_the_custom_home(self):
        folder = os.path.join(self.home, "projects", "shop")
        os.makedirs(folder)
        with open(os.path.join(folder, "abc.jsonl"), "w") as f:
            f.write("{}\n")
        self.env.pop("CLAUDE_PROJECTS_DIR", None)
        self.ok(os.path.join(SKILLS, "retro", "scripts", "lookups.py"), "abc")


if __name__ == "__main__":
    unittest.main()
