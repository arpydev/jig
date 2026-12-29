"""Tests for `jig status` on a single-ticket run that stage.py wrote."""
import json
import os
import re
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_stage  # noqa: E402
from test_status import BINARY, LEDGER, setUpModule, write_json  # noqa: E402, F401


class TicketRuns(test_stage.StageBase):
    """Runs stage.py itself wrote, read back at each kind of stop."""

    def show(self, *extra):
        r = subprocess.run([BINARY, "status", "7", *extra], cwd=self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout) if extra else r.stdout

    def to_build(self):
        self.begin()
        self.ok("advance", "7", "plan")
        self.handover("build")

    def test_a_phase_under_way_names_the_approval_that_ends_it(self):
        self.begin()
        self.assertEqual(self.show("--json")["approvals"], [{"checkpoint": "grill"}])
        self.ok("advance", "7", "plan")
        path = os.path.join(self.runs, "7")
        self.assertEqual(self.show("--json"), {
            "schemaVersion": 1, "run": "7", "kind": "ticket", "branch": None, "worktree": None, "autonomyLevel": 0,
            "phase": "plan", "stage": "A", "host": "claude", "nextHost": None, "finished": None,
            "phases": [{"id": "grill", "state": "done"}, {"id": "plan", "state": "current"}]
            + [{"id": p, "state": "pending"} for p in ("build", "review", "deploy", "verify", "retro")],
            "approvals": [{"checkpoint": "plan"}], "next": [{"action": "continue", "phase": "plan"}],
            "settings": test_stage.SETTINGS, "startCommit": "not recorded", "endCommit": "not recorded",
            "records": {"handoff": path + "-handoff.md", "frictionLog": path + ".md"}})
        self.assertEqual(self.show(), (
            "Run 7: plan phase (stage A), no branch recorded yet, autonomy level 0\n"
            "Host: claude\n\nPhases:\n  [done] grill\n  [current] plan\n  [pending] build\n  [pending] review\n"
            "  [pending] deploy\n  [pending] verify\n  [pending] retro\n\n"
            "Next: carry on with the plan phase, which ends at the plan checkpoint, for the developer's approval\n\n"
            f"Records: {path}-handoff.md, friction log {path}.md\n"
            f"Settings used: {json.dumps(test_stage.SETTINGS, separators=(',', ':'))}\nStart commit: not recorded\nEnd commit: not recorded\n"))

    def test_a_stage_that_is_over_needs_a_fresh_session_for_the_phase_stage_py_names(self):
        self.to_build()
        phase = re.search(r" at the (\w+) phase", self.ok("check", "7", session=None)).group(1)
        self.assertEqual(self.show("--json")["next"], [{"action": "start-session", "phase": phase}])
        self.assertEqual(self.show("--json")["approvals"], [])
        self.assertNotIn("checkpoint", self.show())
        self.assertRegex(self.show(), r"Next: start a fresh session for the build phase: `python3 \S+stage.py start 7`")
        self.ok("start", "7", session="s2")
        self.assertEqual(self.show("--json")["next"], [{"action": "continue", "phase": "build"}])
        self.assertEqual(self.show("--json")["approvals"], [{"checkpoint": "layer"}])

    def next_action(self):
        return [step["action"] for step in self.show("--json")["next"]]

    def test_a_stage_is_over_though_another_session_was_never_ended(self):
        for joined in (("s0", "s1"), ("s1", "s0")):
            with self.subTest(joined=joined):
                shutil.rmtree(self.runs, ignore_errors=True)
                for session in joined:
                    self.ok("start", "7", session=session)
                self.ok("knowledge", "7", "src/")
                self.ok("about", "7", "feature", "Greet by name")
                self.record()
                self.handover("build")
                self.assertEqual((self.next_action(), self.show("--json")["approvals"]), (["start-session"], []))
                self.ok("start", "7", session="s2")
                self.assertEqual(self.next_action(), ["continue"])
                self.handover("deploy", session="s2")
                self.assertEqual(self.next_action(), ["start-session"])
                self.ok("start", "7", session="s0")
                self.assertEqual(self.next_action(), ["continue"])

    def test_a_reopened_phase_needs_a_fresh_session_though_an_earlier_one_ran_it(self):
        self.ok("start", "7", session="s0")
        self.to_build()
        self.ok("start", "7", session="s2")
        self.handover("deploy", session="s2")
        self.ok("start", "7", session="s3")
        self.write_handoff(test_stage.GOOD_HANDOFF.replace("next is build", "next is grill"))
        self.ok("reopen", "7", "grill", session="s3")
        self.assertEqual(self.next_action(), ["start-session"])
        self.ok("start", "7", session="s4")
        self.assertEqual(self.next_action(), ["continue"])

    def test_a_run_that_did_not_record_phases_follows_its_last_session(self):
        for ended, action in ((["b"], "start-session"), (["a"], "continue"), ([], "continue"), (["a", "b"], "start-session")):
            with self.subTest(ended=ended):
                write_json(os.path.join(self.runs, "7-implement.json"),
                           {"phase": "build", "sessions": ["a", "b"], "ended_sessions": ended})
                self.assertEqual(self.next_action(), [action])

    def test_a_session_the_developer_kept_open_still_carries_on(self):
        self.to_build()
        write_json(os.path.join(self.runs, "7-implement.json"), dict(self.state(), stay=["s1"]))
        self.assertEqual(self.show("--json")["next"], [{"action": "continue", "phase": "build"}])

    def test_the_checkpoint_after_each_phase_follows_the_autonomy_level(self):
        checkpoints = {"grill": "grill", "plan": "plan", "build": "layer", "review": "outward", "deploy": None,
                       "verify": "outward", "retro": None}
        for level in (0, 1, 2):
            os.makedirs(self.runs, exist_ok=True)
            with open(os.path.join(self.root, "workflow-runs", "grades.md"), "w") as f:
                f.write(f"**Current autonomy level: {level}.**\n")
            for phase, checkpoint in checkpoints.items():
                with self.subTest(level=level, phase=phase):
                    write_json(os.path.join(self.runs, "7-implement.json"), {"phase": phase, "sessions": ["s1"]})
                    waits = checkpoint and subprocess.run(
                        [sys.executable, LEDGER, "gate", checkpoint, "--repo", self.root], env=self.env,
                        capture_output=True, text=True, check=True).stdout.strip() == "wait"
                    self.assertEqual(self.show("--json")["approvals"], [{"checkpoint": checkpoint}] if waits else [])

    def test_a_finished_run_has_nothing_left(self):
        write_json(os.path.join(self.runs, "7-implement.json"), {
            "phase": "retro", "stage": "D", "sessions": ["s1"], "ended_sessions": [], "stay": [],
            "finished": "2026-12-21", "next_host": "claude",
            "owner": {"host": "codex", "branch": "b", "worktree": "/w"}})
        shown = self.show("--json")
        self.assertEqual((shown["next"], shown["approvals"], shown["finished"]), ([], [], "2026-12-21"))
        self.assertEqual({p["state"] for p in shown["phases"]}, {"done"})
        self.assertEqual((shown["host"], shown["nextHost"], shown["branch"]), ("codex", "claude", "b"))
        text = self.show()
        self.assertIn("Run 7: finished on 2026-12-21, branch b (worktree /w), autonomy level 0\n", text)
        self.assertIn("Host: codex, next claude\n", text)
        self.assertNotIn("Next:", text)


if __name__ == "__main__":
    unittest.main()
