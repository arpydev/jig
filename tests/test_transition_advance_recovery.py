"""Tests for a stage move that was interrupted: run again, it ends the stage once and skips no checkpoint.

A crash is real: a stand-in `git` or `python3`, which `jig advance` runs at each step, kills it there.
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_transition_advance  # noqa: E402
from test_claim_recovery import DIE  # noqa: E402

setUpModule, WAYS = jig_binary.setUpModule, test_transition_advance.WAYS
OVER = "this session's stage is over; write the handoff"
RETRO = ("retro", "--no-pr", "docs only")


class Crash(test_transition_advance.Moving):
    def dying(self, program, step, first=""):
        """A PATH whose <program> kills whoever runs its <step>, after the shell lines in first."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, program)
        real = shutil.which(program)
        with open(path, "w") as f:
            f.write(f'#!/bin/sh\ncase " $* " in *" {step} "*) {first.format(real=real)}\n{DIE};; esac\nexec "{real}" "$@"\n')
        os.chmod(path, 0o755)
        return tmp.name + os.pathsep + self.env["PATH"]

    def go(self, way, *args, yes=True, **options):
        """The move; `yes` brings the developer's, which stage.py always does."""
        if way == "stage.py":
            return self.advance("advance", "7", *args, way=way, **options)
        return self.advance("7", *args, *(["--approved"] if yes else []), **options)

    def killed(self, way, *args, path, **options):
        r = self.go(way, *args, PATH=path, **options)
        self.assertEqual(r.returncode, -signal.SIGKILL, r.stdout + r.stderr)
        return r.stdout

    def bends(self):
        return [json.loads(line)["reason"] for line in self.read(self.log).splitlines()]

    def ended_once(self, phase):
        state = self.state()
        self.assertEqual((state["phase"], state["ended_sessions"].count("s1")), (phase, 1))
        self.assertEqual({"checkpoint", "advancing"} & set(state), set())


class Interrupted(Crash):
    def test_before_anything_is_saved_it_starts_again_and_still_waits(self):
        for way in WAYS:
            with self.subTest(way):
                self.at("plan", ended_sessions=[])
                self.ready("build")
                self.waits("plan", "7", "build")
                before = self.state()
                self.killed(way, "build", path=self.dying("git", "rev-parse"))
                self.assertEqual(self.state(), before)
                self.waits("plan", "7", "build")
                self.assertEqual(self.go(way, "build").returncode, 0)
                self.ended_once("build")

    def test_once_the_yes_is_saved_it_carries_on_without_asking_again(self):
        for way in WAYS:
            for first in ("", '"{real}" "$@"'):
                with self.subTest(way, logged=bool(first)):
                    if os.path.exists(self.log):
                        os.remove(self.log)
                    self.at("build", ended_sessions=[])
                    self.ready("retro")
                    self.killed(way, *RETRO, path=self.dying("python3", "bend", first))
                    state = self.state()
                    self.assertEqual((state["phase"], state["ended_sessions"]), ("build", []))
                    self.assertEqual((state["checkpoint"]["phase"], state["checkpoint"]["status"]), ("retro", "approved"))
                    self.assertEqual(self.go("jig", *RETRO, yes=False).returncode, 0)
                    self.ended_once("retro")
                    self.assertEqual(self.bends(), ["docs only"])

    def test_after_the_stage_ended_it_says_the_same_again_and_ends_nothing_twice(self):
        for way in WAYS:
            with self.subTest(way):
                self.at("plan", ended_sessions=[], handovers=[])
                self.ready("build")
                said = self.killed(way, "build", "--to", "codex", path=self.dying("python3", "stats"))
                self.assertIn("stage A is over", said)
                self.assertEqual((self.state()["phase"], self.state()["ended_sessions"]), ("build", ["s1"]))
                for args in (("build",), ("deploy", "--to", "codex"), ("build", "--to", "claude")):
                    self.assertIn(OVER, self.go(way, *args).stderr)
                r = self.go(way, "build", "--to", "codex", yes=False)
                self.assertEqual((r.returncode, r.stdout), (0, said), r.stderr)
                self.ended_once("build")
                self.assertEqual(len(self.state()["handovers"]), 1)
                self.assertIn(OVER, self.go(way, "build", "--to", "codex").stderr)

    def test_a_brief_nobody_could_read_is_printed_again(self):
        for way in WAYS:
            with self.subTest(way):
                self.at("plan", ended_sessions=[])
                self.ready("build")
                command = (self.command(("advance", "7", "build"), self.root, "s1") if way == "stage.py"
                           else test_transition_advance.jig(["advance", "7", "build", "--approved"], "s1"))
                with open("/dev/full", "w") as full:
                    r = subprocess.run(command, cwd=self.root, env=self.env, stdout=full, stderr=subprocess.PIPE, text=True)
                self.assertEqual((r.returncode, "can't print" in r.stderr), (1, True), r.stderr)
                self.assertIn("stage A is over", self.go(way, "build").stdout)
                self.ended_once("build")

    def test_a_move_in_the_same_session_is_made_once(self):
        self.begin()
        said = self.killed("jig", "plan", path=self.dying("python3", "stats"))
        r = self.go("jig", "plan", yes=False)
        self.assertEqual((r.returncode, r.stdout), (0, said), r.stderr)
        state = self.state()
        self.assertEqual((state["phase"], state["phases_of"]["s1"]), ("plan", ["grill", "plan"]))
        self.assertNotIn("advancing", state)

    def test_a_reopen_is_made_once(self):
        for way in WAYS:
            with self.subTest(way):
                self.at("verify", ended_sessions=[])
                self.ready("plan")
                args = ("reopen", "7", "plan") if way == "stage.py" else ("7", "plan", "--reopen")
                r = self.advance(*args, way=way, PATH=self.dying("python3", "stats"))
                self.assertEqual(r.returncode, -signal.SIGKILL)
                self.assertIn(OVER, self.go(way, "plan").stderr)
                self.assertEqual(self.moves(*args, way=way), r.stdout)
                self.ended_once("plan")


class Changed(Crash):
    """What came after the crash decides whether the retry may still use what was saved."""

    def test_a_yes_does_not_cover_a_commit_made_after_it(self):
        ident = ("-c", "user.email=t@t", "-c", "user.name=t", "-C", self.root)
        commit = ["git", *ident, "commit", "-q", "--allow-empty", "-m", "work"]
        subprocess.run(commit, check=True)
        self.at("build")
        self.ready("retro")
        self.killed("jig", *RETRO, path=self.dying("python3", "bend"))
        subprocess.run(commit, check=True)
        self.waits("outward", "7", *RETRO)
        self.assertEqual(self.state()["phase"], "build")

    def test_once_the_next_session_started_the_old_one_is_over(self):
        self.at("plan")
        self.ready("build")
        self.killed("jig", "build", path=self.dying("python3", "stats"))
        self.ok("start", "7", session="s2")
        self.assertNotIn("advancing", self.state())
        self.assertIn(OVER, self.go("jig", "build").stderr)

    def test_a_record_another_move_left_is_not_this_one(self):
        """Killed after the build began, then moved on by hand to a later phase and back into the same words."""
        self.at("plan")
        self.ready("build")
        self.killed("jig", "build", path=self.dying("python3", "stats"))
        self.save(dict(self.state(), phase="verify", stage="C"))
        self.assertIn(OVER, self.go("jig", "build").stderr)

    def test_the_stats_of_a_retried_stage_end_are_saved(self):
        import test_stage_stats
        test_stage_stats.write_session(self.home, "s1", test_stage_stats.work("s1"))
        self.at("plan")
        self.ready("build")
        self.killed("jig", "build", path=self.dying("python3", "stats"))
        self.assertNotIn("stats", self.state())
        self.assertEqual(self.go("jig", "build").stderr, "")
        self.assertEqual(list(self.state()["stats"]), ["s1"])
        self.ended_once("build")

    def test_a_retry_waits_for_a_run_whose_state_is_being_saved(self):
        import fcntl
        self.at("plan")
        self.ready("build")
        with open(os.path.join(self.runs, "7-state.lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            command = test_transition_advance.jig(["advance", "7", "build", "--approved"], "s1")
            with subprocess.Popen(command, cwd=self.root, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as call:
                with self.assertRaises(subprocess.TimeoutExpired):
                    call.wait(1)
                self.assertEqual(self.state()["phase"], "plan")
                fcntl.flock(lock, fcntl.LOCK_UN)
                call.communicate(timeout=30)
                self.assertEqual(call.returncode, 0)
        self.ended_once("build")


if __name__ == "__main__":
    unittest.main()
