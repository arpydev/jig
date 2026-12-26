"""The run and stage rules through the guards and through stage.py. The rules alone are tested in src/policy."""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_resolve  # noqa: E402

setUpModule = test_resolve.setUpModule
START_SESSION = "mcp__ccd_session__start_session"
OVER = "this session's stage is over"
SESSIONS = {"over": True, "stayed": False, "open": False, "stranger": False}
STATE = {"run": "7", "phase": "build", "stage": "B", "sessions": ["over", "stayed", "open"],
         "ended_sessions": ["over", "stayed"], "stay": ["stayed"]}


class SameAnswer(test_resolve.Project):
    """One case through the guard and through the driver gets one answer."""

    def setUp(self):
        super().setUp()
        self.put(test_resolve.LEGACY)
        os.makedirs(self.runs)

    def save(self, state):
        with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
            json.dump(state, f)

    def guard_says_over(self, session):
        reason = self.hook("stage-guard", "Bash", {"command": "make"}, session)[1]
        return OVER in (reason or "")

    def assert_agree(self, state, sessions):
        for session, over in sessions.items():
            self.save(state)
            self.assertEqual(self.guard_says_over(session), over, session)
            for command in (("start", "7"), ("knowledge", "7", "src"), ("done", "7", "a layer"),
                            ("finish", "7")):
                with self.subTest(session=session, command=command[0]):
                    self.save(state)
                    r = self.run_py(test_resolve.STAGE, *command, "--session", session)
                    self.assertEqual(OVER in r.stderr, over, r.stdout + r.stderr)
                    self.assertNotIn("Traceback", r.stderr)

    def test_the_guard_and_every_stage_command_agree_whose_stage_is_over(self):
        self.assert_agree(STATE, SESSIONS)

    def test_an_ended_session_runs_only_what_carries_the_run_on(self):
        self.save(STATE)
        with open(os.path.join(test_resolve.CORE, "tests", "fixtures", "stage-over", "commands.json")) as f:
            commands = json.load(f)
        for answer, expected in (("allowed", None), ("denied", "deny")):
            for command in commands[answer]:
                with self.subTest(command=command):
                    self.assertEqual(self.hook("stage-guard", "Bash", {"command": command}, "over")[0], expected)
        for tool, given in (("Edit", {"file_path": os.path.join(self.root, "a.py")}), ("Write", {"file_path": "/x"}),
                            ("Edit", {"file_path": "/x", "command": "git push"})):
            self.assertEqual(self.hook("stage-guard", tool, given, "over")[0], "deny")
        for tool, expected in (("mcp__ccd_turn__wrap_up", None), ("mcp__ccd_turn__update_plan", "deny")):
            self.assertEqual(self.hook("stage-guard", tool, {}, "over")[0], expected, tool)

    def test_they_agree_on_a_state_saved_without_a_stay_list(self):
        self.save({k: v for k, v in STATE.items() if k != "stay"})
        self.assertTrue(self.guard_says_over("over"))
        for command in (("knowledge", "7", "src"), ("finish", "7")):
            with self.subTest(command[0]):
                self.assertIn(OVER, self.refused(test_resolve.STAGE, *command, "--session", "over"))

    def test_the_guard_passes_the_brief_the_driver_prints_even_from_a_path_with_a_space(self):
        self.save(dict(STATE, criteria="- AC1"))
        os.makedirs(self.home, exist_ok=True)
        os.symlink(test_resolve.SKILLS, os.path.join(self.home, "skills"))
        for name, text in (("7-handoff.md", "# 7 handoff: next is build\n\n## Decisions\n\n## Open questions\n"),
                           ("7-plan.md", "## Changes\n\n| a | b |\n")):
            with open(os.path.join(self.runs, name), "w") as f:
                f.write(text)
        core = os.path.join(self.top, "my jig")
        os.symlink(test_resolve.CORE, core)
        for stage in (test_resolve.STAGE, os.path.join(core, "skills", "implement", "scripts", "stage.py")):
            with self.subTest(stage=stage):
                skills = os.path.dirname(os.path.dirname(os.path.dirname(stage)))
                r = subprocess.run([jig_binary.BINARY, "advance", "7", "--check"], cwd=self.root, capture_output=True,
                                   text=True, env=dict(self.env, JIG_SKILLS=skills, JIG_SESSION_ID="s1"))
                brief = r.stdout.split("Brief for the fresh session:\n")[1]
                self.assertIn("start 7", brief)
                self.assertIsNone(self.hook("stage-guard", START_SESSION, {"prompt": brief}, "over")[0], brief)

    def test_jig_lists_the_sessions_whose_stage_is_over(self):
        self.save(STATE)
        self.assertEqual(self.jig("ended", "7"), "over\n")

    def test_stage_stops_with_how_to_install_jig_when_it_cant_ask(self):
        self.save(STATE)
        for command in (("knowledge", "7", "src"), ("done", "7", "a layer"), ("finish", "7")):
            with self.subTest(command[0]):
                said = self.refused(test_resolve.STAGE, *command, "--session", "open", JIG_BIN_DIR=self.top)
                self.assertIn("Jig's skills need the `jig` program", said)

    def test_joining_through_either_driver_opens_the_run_guard(self):
        self.assertEqual(self.edit("ticket")[0], "deny")
        self.ok(test_resolve.STAGE, "start", "8", "--session", "ticket")
        self.assertIsNone(self.edit("ticket")[0])
        self.assertEqual(self.edit("spec")[0], "deny")
        self.start_spec("--session", "spec")
        self.assertIsNone(self.edit("spec")[0])


if __name__ == "__main__":
    unittest.main()
