"""Tests for copying a run's session events: `jig events`, and the stage ends that copy without being asked."""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_drive  # noqa: E402
import test_stage  # noqa: E402

setUpModule = jig_binary.setUpModule


def row(uuid, content, kind="assistant"):
    return {"type": kind, "uuid": uuid, "timestamp": "2026-12-27T10:00:00Z", "message": {"content": content}}


def call(uuid, ident):
    return row(uuid, [{"type": "tool_use", "id": ident, "name": "Bash", "input": {"command": "ls made-up"}}])


def result(uuid, ident, text):
    return row(uuid, [{"type": "tool_result", "tool_use_id": ident, "content": text}], "user")


class Copying(test_stage.StageBase):
    def setUp(self):
        super().setUp()
        self.env["CLAUDE_CONFIG_DIR"] = self.home

    def transcript(self, session, *rows):
        folder = os.path.join(self.home, "projects", "p")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, f"{session}.jsonl"), "a") as f:
            f.writelines((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in rows)

    def events(self, *args):
        command = [jig_binary.BINARY, "events", *args]
        return subprocess.run(command, cwd=self.root, env=self.env, capture_output=True, text=True)

    def saved(self, session="s1"):
        path = os.path.join(self.runs, "7-events", f"{session}.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return [json.loads(line)["event"] for line in f]


class Command(Copying):
    def test_it_copies_each_session_of_the_run_and_prints_its_figures(self):
        self.ok("start", "7")
        self.ok("start", "7", session="s2")
        self.transcript("s1", call("u1", "c1"), result("u2", "c1", "x" * 32_000), "{broken")
        self.transcript("s2", call("u3", "c3"), result("u4", "c3", "short"))
        r = self.events("7")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(r.stdout, "s1: 3 events, 1 gaps, 1 results shortened, 50% of result text kept\n"
                                   "s2: 2 events, 0 gaps, 0 results shortened, 100% of result text kept\n")

    def test_a_session_with_no_transcript_is_a_gap(self):
        self.ok("start", "7")
        r = self.events("7")
        self.assertEqual(r.stdout, "s1: 1 events, 1 gaps, 0 results shortened, no result text\n", r.stderr)

    def test_each_session_is_read_by_the_host_that_ran_it(self):
        self.ok("start", "7", "--host", "codex")
        self.transcript("s1", call("u1", "c1"))
        r = self.events("7")
        self.assertEqual(r.stdout, "s1: 1 events, 1 gaps, 0 results shortened, no result text\n", r.stderr)
        self.assertEqual(self.saved(), ["gap"])

    def test_a_run_that_does_not_exist_is_refused(self):
        r = self.events("8")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no run 8", r.stderr)


class StageEnd(Copying):
    def setUp(self):
        super().setUp()
        self.begin()
        self.transcript("s1", call("u1", "c1"), "{broken")

    def test_advance_copies_the_run(self):
        self.handover("build")
        self.assertEqual(self.saved(), ["action", "gap"])

    def commit_everything(self):
        """`jig free` wants a clean checkout: the test's own folders are not the run's work."""
        with open(os.path.join(self.root, ".gitignore"), "w") as f:
            f.write("home/\nworkflow-runs/\n")
        ident = ("-c", "user.email=t@example.invalid", "-c", "user.name=t")
        for args in (["add", "-A"], ["commit", "-q", "-m", "init"]):
            subprocess.run(["git", "-C", self.root, *ident, *args], check=True)

    def test_free_copies_the_run(self):
        self.commit_everything()
        self.write_handoff(test_stage.GOOD_HANDOFF)
        self.handover("build")
        self.ok("start", "7", session="b")
        self.transcript("b", call("u2", "c2"))
        self.write_handoff(test_stage.GOOD_HANDOFF)
        r = subprocess.run(jig_binary.as_session(["free", "7"], "b"), cwd=self.root, env=self.env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.saved("b"), ["action"])

    def test_finish_copies_the_run(self):
        self.ok("stay", "7")
        path = os.path.join(self.runs, "7-implement.json")
        state = {**self.state(), "phase": "retro", "stage": "D"}
        with open(path, "w") as f:
            json.dump(state, f)
        self.ok("finish", "7")
        self.assertEqual(self.saved(), ["action", "gap"])

    def test_a_copy_that_fails_is_one_warning_and_the_stage_still_ends(self):
        with open(os.path.join(self.runs, "7-events"), "w") as f:
            f.write("in the way")
        self.write_handoff(test_stage.GOOD_HANDOFF)
        r = self.stage("advance", "7", "build")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr.count("can't copy the run's events"), 1, r.stderr)


class SpecRun(test_drive.RunRepo):
    def test_a_finished_step_copies_the_run(self):
        self.env["CLAUDE_CONFIG_DIR"] = self.tmp.name
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main", "--session", "a")
        self.ok("done", "s1", "tickets", "--session", "a")
        self.assertTrue(os.listdir(os.path.join(self.runs, "s1-events")))


if __name__ == "__main__":
    unittest.main()
