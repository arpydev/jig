"""Tests for moving a ticket run between stages: `jig advance`, and `stage.py advance`, `reopen` and `check`, which
hand over to it.

test_transition_advance_suites.py runs the stage suites again through `jig`. This covers what only `jig advance` decides,
a checkpoint that waits for the developer, and that both ways answer alike. test_transition_advance_recovery.py covers
interruptions.
"""
import json
import os
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_stage  # noqa: E402

setUpModule = jig_binary.setUpModule
WAYS = ("jig", "stage.py")
ASK = 3
STAGES = {"grill": "A", "plan": "A", "build": "B", "deploy": "C", "verify": "C", "review": "D", "retro": "D"}


def jig(args, session):
    as_session = [f"JIG_SESSION_ID={session}"] if session else []
    return ["env", *as_session, jig_binary.BINARY, *args]


class Moving(test_stage.StageBase):
    """A run past its grill, with all its next stage needs saved."""

    def setUp(self):
        super().setUp()
        self.state_path = os.path.join(self.runs, "7-implement.json")
        self.log = os.path.join(self.root, "overrides.jsonl")
        self.env["JIG_OVERRIDES_LOG"] = self.log

    def advance(self, *args, session="s1", way="jig", **env):
        """One call to `jig advance`, or to stage.py, with nothing added to it."""
        command = self.command(args, self.root, session) if way == "stage.py" else jig(["advance", *args], session)
        return subprocess.run(command, cwd=self.root, env=dict(self.env, **env), capture_output=True, text=True)

    def moves(self, *args, **options):
        r = self.advance(*args, **options)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def at(self, phase, **fields):
        """The run at <phase>, in session s1."""
        if not os.path.exists(self.state_path):
            self.begin()
        self.save({**self.state(), "phase": phase, "stage": STAGES[phase], **fields})

    def save(self, state):
        with open(self.state_path, "w") as f:
            json.dump({key: value for key, value in state.items() if value is not None}, f)

    def level(self, n):
        os.makedirs(self.runs, exist_ok=True)
        with open(os.path.join(os.path.dirname(self.runs), "grades.md"), "w") as f:
            f.write(f"**Current autonomy level: {n}.**\n")

    def ready(self, phase):
        self.write_handoff(test_stage.GOOD_HANDOFF.replace("next is build", f"next is {phase}"))

    def read(self, path):
        if not os.path.exists(path):
            return ""
        with open(path) as f:
            return f.read()

    def decisions(self):
        return self.read(os.path.join(self.runs, "7-decisions.md"))

    def head(self):
        r = subprocess.run(["git", "-C", self.root, "rev-parse", "--verify", "-q", "HEAD"], capture_output=True, text=True)
        return r.stdout.strip()

    def commit(self):
        ident = ("-c", "user.email=t@t", "-c", "user.name=t", "-C", self.root)
        subprocess.run(["git", *ident, "commit", "-q", "--allow-empty", "-m", "work"], check=True)
        return self.head()

    def waits(self, checkpoint, *args, level=0):
        r = self.advance(*args)
        self.assertEqual((r.returncode, r.stdout), (ASK, ""), r.stderr)
        self.assertIn(f"the {checkpoint} checkpoint waits for the developer (autonomy level {level})", r.stderr)
        self.assertIn("--approved", r.stderr)
        given = {"with": list(args[2:])} if args[2:] else {}
        given |= {"commit": self.head()} if self.head() else {}
        self.assertEqual(self.state()["checkpoint"], {"phase": args[1], "status": "waiting", **given})
        gate = subprocess.run(jig(["gate", args[0]], "s1"), cwd=self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual((gate.returncode, f"starting the {args[1]} phase" in gate.stdout), (ASK, True), gate.stderr)


class Checkpoint(Moving):
    """A checkpoint waits until the developer's yes, whatever else is ready."""

    def test_a_valid_handoff_is_no_approval_at_any_level(self):
        for level in (0, 2):
            with self.subTest(level=level):
                self.level(level)
                self.at("plan", ended_sessions=[])
                self.ready("build")
                for _ in range(2):
                    self.waits("plan", "7", "build", level=level)
                    state = self.state()
                    self.assertEqual((state["phase"], state["stage"], state["ended_sessions"]), ("plan", "A", []))
                self.moves("7", "build", "--approved")
                state = self.state()
                self.assertEqual((state["phase"], state["ended_sessions"]), ("build", ["s1"]))
                self.assertNotIn("checkpoint", state)
                self.assertEqual(self.decisions(), "")

    def test_a_move_within_a_stage_waits_too(self):
        self.begin()
        self.waits("grill", "7", "plan")
        self.assertEqual(self.state()["phase"], "grill")

    def test_a_layer_waits_at_level_0_and_passes_at_level_2_with_a_line_in_the_decision_log(self):
        self.at("build")
        self.ready("verify")
        self.waits("layer", "7", "verify")
        self.level(2)
        self.assertIn("passed the layer checkpoint without asking", self.moves("7", "verify"))
        self.assertEqual((self.state()["phase"], self.state()["ended_sessions"]), ("verify", ["s1"]))
        self.assertNotIn("checkpoint", self.state())
        self.assertIn("passed the layer checkpoint without asking: 7 moves from build to verify. "
                      "Why: autonomy level 2 allows it\n", self.decisions())

    def test_a_jump_waits_for_every_checkpoint_it_would_pass(self):
        self.level(2)
        for phase, to, checkpoint, extra in (("grill", "verify", "grill", ()), ("plan", "review", "plan", ()),
                                             ("build", "retro", "outward", ("--no-pr", "a test"))):
            with self.subTest(phase=phase, to=to):
                self.at(phase, checkpoint=None)
                self.ready(to)
                self.waits(checkpoint, "7", to, *extra, level=2)
                self.assertEqual((self.state()["phase"], self.decisions()), (phase, ""))
        self.assertEqual(self.read(self.log), "", "nothing moved, so no rule was bent")

    def test_only_a_yes_for_this_phase_counts(self):
        for left in ({"phase": "plan", "status": "approved"}, {"phase": "build"}, {"phase": "build", "status": True},
                     "approved", ["build", "approved"]):
            with self.subTest(left=left):
                self.at("plan", checkpoint=left)
                self.ready("build")
                self.waits("plan", "7", "build")

    def test_a_refusal_keeps_the_checkpoint_waiting_even_with_the_yes(self):
        self.at("plan")
        self.ready("build")
        self.waits("plan", "7", "build")
        self.ready("verify")
        r = self.advance("7", "build", "--approved")
        self.assertEqual((r.returncode, "'next is build'" in r.stderr), (1, True), r.stderr)
        self.assertEqual(self.state()["checkpoint"], {"phase": "build", "status": "waiting"})

    def test_a_yes_covers_only_the_commit_the_developer_was_asked_about(self):
        for way, *yes in (("jig", "7", "build", "--approved"), ("stage.py", "advance", "7", "build")):
            for saved in ("waiting", "approved"):
                with self.subTest(way=way, saved=saved):
                    self.commit()
                    self.at("plan", ended_sessions=[], checkpoint=None, handoff_time=None)
                    self.ready("build")
                    self.waits("plan", "7", "build")
                    self.save({**self.state(), "checkpoint": {**self.state()["checkpoint"], "status": saved}})
                    later = self.commit()
                    r = self.advance(*yes, way=way)
                    self.assertEqual((r.returncode, r.stdout), (ASK, ""), r.stderr)
                    self.assertIn("has changed since the developer was asked", r.stderr)
                    self.assertIn("the plan checkpoint waits for the developer", r.stderr)
                    state = self.state()
                    self.assertEqual((state["phase"], state["ended_sessions"]), ("plan", []))
                    self.assertEqual(state["checkpoint"], {"phase": "build", "status": "waiting", "commit": later})
                    self.moves(*yes, way=way)
                    self.assertEqual(self.state()["phase"], "build")

    def test_a_checkpoint_saved_without_its_commit_takes_the_yes_as_before(self):
        self.commit()
        self.at("plan", checkpoint={"phase": "build", "status": "waiting"})
        self.ready("build")
        self.moves("7", "build", "--approved")
        self.assertEqual(self.state()["phase"], "build")

    def test_a_move_that_passes_no_checkpoint_needs_no_yes_and_drops_one_that_waited(self):
        waiting = {"phase": "review", "status": "waiting"}
        for phase, to in (("verify", "build"), ("deploy", "verify")):
            with self.subTest(phase=phase):
                self.at(phase, checkpoint=waiting)
                self.moves("7", to)
                self.assertEqual((self.state()["phase"], self.state().get("checkpoint")), (to, None))
        self.at("verify", checkpoint=waiting)
        self.moves("7", "verify")
        self.assertEqual(self.state()["checkpoint"], waiting, "the run didn't move")
        self.ready("plan")
        self.moves("7", "plan", "--reopen")
        self.assertNotIn("checkpoint", self.state())

    def test_a_ledger_nobody_can_read_passes_nothing(self):
        self.at("build")
        self.ready("verify")
        with open(os.path.join(os.path.dirname(self.runs), "grades.md"), "w") as f:
            f.write("no level\n")
        before = self.state()
        r = self.advance("7", "verify")
        self.assertEqual((r.returncode, "has no '**Current autonomy level" in r.stderr), (1, True), r.stderr)
        self.assertEqual(self.state(), before)

    def test_stage_py_brings_the_developers_yes(self):
        self.at("plan")
        self.ready("build")
        self.waits("plan", "7", "build")
        self.ok("advance", "7", "build")
        self.assertEqual(self.state()["phase"], "build")
        self.assertNotIn("checkpoint", self.state())


class Same(Moving):
    """Every rule for leaving a stage answers word for word the same through both."""

    def both_say(self, old, new, code, says):
        before = self.read(self.state_path)
        answers = []
        for way, args in (("jig", new), ("stage.py", old)):
            self.save(json.loads(before))
            r = self.advance(*args, way=way)
            answers.append((r.returncode, r.stdout, r.stderr, self.state()))
        self.assertEqual(answers[0], answers[1])
        self.assertEqual(answers[0][0], code, answers[0])
        self.assertIn(says, answers[0][1] + answers[0][2])

    def advances(self, *args, code=1, says):
        self.both_say(("advance", "7", *args), ("7", *args, "--approved"), code, says)

    def reopens(self, phase, code, says):
        self.both_say(("reopen", "7", phase), ("7", phase, "--reopen"), code, says)

    def checks(self, code, says):
        self.both_say(("check", "7"), ("7", "--check"), code, says)

    def test_leaving_the_grill_and_the_plan(self):
        self.ok("start", "7")
        self.advances("plan", says="before the knowledge check: run `stage.py knowledge 7")
        self.ok("knowledge", "7", "src/")
        self.advances("plan", "--to", "codex", says="--to names the host for the next stage")
        self.advances("build", says="stage.py criteria 7 <file>")
        self.record()
        self.advances("build", says="so write the handoff before this session ends")
        self.ready("build")
        self.advances("build", "--to", "codex", code=0, says="Next host: codex")
        self.save(dict(self.state(), phase="grill", stage="A", ended_sessions=[], next_host="claude"))
        self.ready("build")
        self.advances("build", code=0, says="7: stage A is over; the build phase runs in a fresh session on claude.\n")
        self.save(dict(self.state(), phase="grill", stage="A", ended_sessions=[]))
        self.advances("plan", code=0, says="7: plan phase (stage A), same session. Read now: ")

    def test_leaving_the_later_phases(self):
        self.at("build")
        self.advances("review", "--to", "codex", says="Codex doesn't run the review phase or later (#68)")
        self.advances("retro", says="this branch has no open pull request (")
        with open(os.path.join(self.runs, "7-plan.json"), "w") as f:
            f.write("{}")
        self.advances("deploy", says="can't advance to deploy: the proof diagram doesn't match the plan diagram: "
                                     "there is none yet")
        self.at("verify", ended_sessions=["s1"])
        self.advances("review", says="this session's stage is over; write the handoff, run `~/.jig/bin/jig advance 7 --check`")
        self.reopens("plan", 1, "this session's stage is over; carry on")

    def test_a_sign_off_check_that_says_nothing_is_named_by_its_exit_code(self):
        settings = dict(test_stage.SETTINGS, signedOff="exit 4 #")
        with open(os.path.join(self.root, ".claude", "workflow.json"), "w") as f:
            json.dump(settings, f)
        self.at("review")
        self.advances("retro", "--no-pr", "docs", says="the project's signedOff check says no:\nexit 4\n")

    def test_without_gh_it_says_so_and_a_reason_still_gets_past(self):
        folder = os.path.join(self.root, "no-gh")
        os.makedirs(folder)
        for program in ("git", "python3", "sh", "env"):
            os.symlink(shutil.which(program), os.path.join(folder, program))
        self.env["PATH"] = folder
        self.at("review")
        self.advances("retro", says="can't run gh: ")
        self.advances("retro", "--no-pr", "docs", code=0, says="7: retro phase (stage D), same session")

    def test_reopening_and_checking(self):
        self.at("verify")
        self.reopens("review", 1, "review is not before the current verify phase; use advance")
        self.ready("review")
        self.reopens("plan", 1, "the agreed scope change")
        self.checks(1, "handoff not ready:\n- the first line must say 'next is verify'")
        self.ready("verify")
        self.checks(0, " bytes). Brief for the fresh session:\nContinue implement for 7 at the verify phase.")
        self.ready("plan")
        self.reopens("plan", 0, "7: reopened at the plan phase (stage A)")

    def test_a_run_nobody_started(self):
        for way, args in (("jig", ("8", "plan", "--approved")), ("stage.py", ("advance", "8", "plan"))):
            r = self.advance(*args, way=way)
            self.assertEqual((r.returncode, r.stderr), (1, "no run for 8; run `stage.py start 8` first\n"))

    def test_wrong_usage(self):
        self.begin()
        for args in ((), ("7",), ("7", "ship"), ("7", "plan", "--no-pr"), ("7", "plan", "--to", "vim"),
                     ("7", "plan", "--what"), ("7", "grill", "--reopen", "--no-pr", "x"),
                     ("7", "grill", "--reopen", "--to", "codex"), ("7", "grill", "--reopen", "--approved"),
                     ("7", "plan", "--check"), ("7", "plan", "--no-pr", "x", "--no-pr", "y")):
            with self.subTest(args=args):
                r = self.advance(*args)
                self.assertEqual((r.returncode, r.stderr[:18]), (2, "usage: jig advance"))
        r = self.advance("7", "plan", session=None)
        self.assertEqual((r.returncode, "no session id" in r.stderr), (1, True))


class Older(Moving):
    """A run saved before `jig` made the move, at each stage, with fields `jig` doesn't know."""

    KEPT = {"somebodys": {"nested": [1, None, "é"], "ratio": 0.25}, "retro_baseline": {"/r": {"ahead": 0}}}
    CHANGED = ("phase", "stage", "ended_sessions", "phases_of", "handoff_time")
    FROM = (("grill", "plan"), ("plan", "build"), ("build", "deploy"), ("deploy", "verify"), ("verify", "review"),
            ("review", "retro", "--no-pr", "a test"))

    def started_before(self, phase):
        """The state the Python driver left at its build stage, moved to <phase>, with the brief's parts saved."""
        shutil.rmtree(self.runs, ignore_errors=True)
        os.makedirs(self.runs)
        old = json.loads(self.read(os.path.join(jig_binary.CORE, "tests/fixtures/switch/ticket/7-implement.json")))
        self.save({**old, "phase": phase, "stage": STAGES[phase], **self.KEPT, "criteria": "- AC1", "done": ["Form"]})
        with open(os.path.join(self.runs, "7-plan.md"), "w") as f:
            f.write(test_stage.PLAN)

    def rest(self):
        return {key: value for key, value in self.state().items() if key not in self.CHANGED}

    def test_it_carries_on_from_each_stage_and_keeps_what_it_does_not_know(self):
        for way in WAYS:
            for phase, to, *extra in self.FROM:
                with self.subTest(way=way, phase=phase):
                    self.started_before(phase)
                    before = self.rest()
                    self.ready(to)
                    args = ("advance", "7", to) if way == "stage.py" else ("7", to, "--approved")
                    self.moves(*args, *extra, session="now", way=way)
                    ends = STAGES[to] != STAGES[phase]
                    state = self.state()
                    self.assertEqual((state["phase"], state["stage"]), (to, STAGES[to]))
                    self.assertEqual(self.rest(), before)
                    self.assertEqual(state["ended_sessions"], ["planner", "now"] if ends else ["planner"])
                    self.assertEqual(state["phases_of"].get("now"), None if ends else [to])

    def test_one_from_before_its_lists_were_kept_carries_on(self):
        for to, *flags in (("build", "--approved"), ("grill", "--reopen"), ("grill",)):
            with self.subTest(to=to, flags=flags):
                self.started_before("plan")
                self.save({**self.state(), **dict.fromkeys(("ended_sessions", "stay", "phases_of", "owner", "hosts",
                                                           "handovers", "handoff_time", "next_host", "stage"))})
                self.ready(to)
                self.moves("7", to, *flags)
                self.assertEqual(self.state()["phase"], to)


class OnlyHandsOver(Moving):
    """stage.py passes its words on, and decides and saves nothing itself."""

    def test_each_old_command_becomes_jig(self):
        self.begin()
        folder = os.path.join(self.root, "stand-in")
        os.makedirs(folder)
        with open(os.path.join(folder, "jig"), "w") as f:
            f.write('#!/bin/sh\nshift 2\n[ "$1" = --version ] && exit 0\n'
                    'printf "%s|" "$JIG_SESSION_ID" "$(pwd)" "$@"\nexit 7\n')
        os.chmod(os.path.join(folder, "jig"), 0o755)
        before = self.read(self.state_path)
        reasons = ("--no-pr", "it's docs", "--skip-diagram", "no Node", "--not-signed-off", "later")
        for args, passed in ((("advance", "7", "retro", *reasons, "--to", "codex", "--oversized"),
                              ("7", "retro", "--approved", *reasons, "--to", "codex", "--oversized")),
                             (("advance", "7", "build"), ("7", "build", "--approved")),
                             (("reopen", "7", "plan", "--oversized"), ("7", "plan", "--reopen", "--oversized")),
                             (("check", "7"), ("7", "--check"))):
            with self.subTest(args=args):
                r = self.advance(*args, way="stage.py", JIG_BIN_DIR=folder)
                said = "".join(f"{word}|" for word in ("s1", self.root, "advance", *passed))
                self.assertEqual((r.returncode, r.stdout, r.stderr), (7, said, ""))
        self.assertEqual(self.read(self.state_path), before)


if __name__ == "__main__":
    unittest.main()
