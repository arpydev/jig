"""A new session takes over a run whose earlier session stopped without ending, once the developer types
`override take-over <reason>` in it."""
import fcntl
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

from typed_rows import type_into  # noqa: E402
import jig_binary
import test_stage_owner as owners
from file_locks import blocked_on
from test_stage import CORE, GOOD_HANDOFF, StageBase, setUpModule  # noqa: F401

HOOKS = os.path.join(CORE, "hooks")
WORDS = "override take-over"


class Takeover(StageBase):
    """Session b builds in wt1 and stops without ending; session c is in its own fresh worktree."""

    git, at, owner, to_build, end_stage, fresh_worktree, branches = (
        getattr(owners.OwnerTest, name)
        for name in ("git", "at", "owner", "to_build", "end_stage", "fresh_worktree", "branches"))

    def setUp(self):
        super().setUp()
        self.sess = "s1"
        self.env.update(owners.GIT_ENV)
        self.git("add", ".claude/workflow.json", cwd=self.root)
        self.git("commit", "-q", "-m", "init", cwd=self.root)
        self.wt1 = os.path.join(self.root, "wt1")
        self.git("worktree", "add", "-q", self.wt1, "-b", "7-run", cwd=self.root)
        self.to_build(self.wt1)
        self.wt2 = self.fresh_worktree(live=True)

    def hooked(self, guard, **payload):
        argv, env = jig_binary.guard(HOOKS, guard, self.env)
        r = subprocess.run(argv, input=json.dumps(payload), capture_output=True, text=True, check=True, env=env)
        return r.stdout

    def type(self, prompt, session="c"):
        event = {"hook_event_name": "UserPromptSubmit", "prompt": prompt, "session_id": session, "cwd": self.wt2}
        type_into(*jig_binary.guard(HOOKS, "run-guard", self.env), event, self.env["CLAUDE_HOME"])

    def take(self, session="c", expect=0):
        return self.at(self.wt2, "start", "7", session=session, expect=expect)

    def logged(self):
        path = self.env["JIG_OVERRIDES_LOG"]
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return [(e["guard"], e["reason"], e["session"]) for e in map(json.loads, f)]

    def refused_and_unchanged(self):
        before = self.state()
        err = self.take(expect=1)
        self.assertIn("hasn't ended", err)
        self.assertIn("override take-over <reason>", err)
        self.assertEqual(self.state(), before)
        self.assertEqual(self.git("branch", "--show-current", cwd=self.wt1).strip(), "7-run")
        self.assertEqual(self.logged(), [])

    def test_without_the_words_it_refuses_and_names_them(self):
        self.refused_and_unchanged()

    def test_another_guards_words_do_not_count(self):
        self.type("override stage-guard the session crashed")
        self.refused_and_unchanged()

    def test_words_typed_in_another_session_do_not_count(self):
        self.type(f"{WORDS} the session crashed", session="d")
        self.refused_and_unchanged()

    def test_taking_the_run_from_another_host_is_not_a_takeover(self):
        err = self.at(self.wt2, "start", "7", "--take", "x", session="c",
                      env={"CODEX_THREAD_ID": "t1", "CLAUDECODE": None}, expect=1)
        self.assertIn("hasn't ended", err)

    def test_with_the_words_the_run_moves_and_the_reason_is_logged_once(self):
        self.type(f"{WORDS} the session crashed")
        self.take()
        self.assertEqual(self.owner()["worktree"], os.path.realpath(self.wt2))
        self.assertEqual(self.git("branch", "--show-current", cwd=self.wt2).strip(), "7-run")
        state = self.state()
        self.assertEqual(state["taken_over"], ["b"])
        self.assertIn("b", state["ended_sessions"])
        self.assertEqual(self.logged(), [("take-over", "the session crashed", "c")])
        self.take()
        self.assertEqual(len(self.logged()), 1)

    def test_every_unended_session_is_taken_over_even_one_told_to_stay(self):
        self.at(self.wt1, "stay", "7", session="b")
        self.at(self.wt1, "start", "7", session="d")
        self.type(f"{WORDS} both stopped")
        self.take()
        state = self.state()
        self.assertEqual(state["taken_over"], ["b", "d"])
        self.assertNotIn("b", state["stay"])

    def guarded(self, session, tool, cwd=None, **tool_input):
        out = self.hooked("stage-guard", hook_event_name="PreToolUse", tool_name=tool, tool_input=tool_input,
                          session_id=session, cwd=cwd or self.wt2)
        return json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"] if out else None

    def test_the_old_session_is_refused_every_tool_even_after_it_was_told_to_stay(self):
        self.at(self.wt1, "stay", "7", session="b")
        self.type(f"{WORDS} crashed")
        self.take()
        path = os.path.join(self.runs, "7-implement.json")
        head = self.git("rev-parse", "7-run", cwd=self.root).strip()
        state = {**self.state(), "proof": {"commit": head, "base": head}}
        with open(path, "w") as f:
            json.dump(state, f)
        stage = "python3 ~/.claude/skills/implement/scripts/stage.py"
        commands = [f"{stage} stay 7", f"{stage} done 7 x", "~/.jig/bin/jig advance 7 deploy --approved",
                    "~/.jig/bin/jig implement 7", "git push", "gh pr create"]
        calls = [("Edit", {"file_path": os.path.join(self.wt1, "a.py")}), ("Read", {"file_path": self.wt1}),
                 *(("Bash", {"command": c}) for c in commands)]
        for tool, given in calls:
            self.assertIn("took over", self.guarded("b", tool, **given) or "", f"{tool} {given}")
            self.assertIsNone(self.guarded("c", tool, **given), f"{tool} {given}")

    def test_the_old_session_is_refused_from_a_folder_outside_the_project(self):
        self.type(f"{WORDS} crashed")
        self.take()
        outside = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, outside)
        push = f"git -C {self.wt2} push"
        self.assertIn("took over", self.guarded("b", "Bash", cwd=outside, command=push) or "")
        self.assertIsNone(self.guarded("c", "Bash", cwd=outside, command=push))

    def test_no_override_lets_the_old_session_through(self):
        self.type(f"{WORDS} crashed")
        self.take()
        self.type("override stage-guard one more push", session="b")
        refused = self.guarded("b", "Bash", command="git push") or ""
        self.assertIn("took over", refused)
        self.assertNotIn("override", refused)

    def test_a_command_that_read_the_run_before_the_takeover_cannot_undo_it(self):
        with open(os.path.join(self.runs, "7-state.lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            late = subprocess.Popen(self.command(["done", "7", "late"], self.wt1, "b"), cwd=self.wt1, env=self.env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            self.addCleanup(late.kill)
            self.wait_until_blocked_on(lock, late)
            state = {**self.state(), "taken_over": ["b"]}
            with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
                json.dump(state, f)
        out = late.communicate(timeout=30)[0]
        self.assertNotEqual(late.returncode, 0, out)
        self.assertIn("took over", out)
        self.assertEqual(self.state(), state)

    def wait_until_blocked_on(self, lock, process):
        deadline = time.time() + 30
        while time.time() < deadline and process.poll() is None:
            if blocked_on(lock):
                return
            time.sleep(0.02)
        self.fail("the command never waited for the run's lock")

    def test_stay_and_done_refuse_in_the_old_session_with_the_hooks_off(self):
        self.type(f"{WORDS} crashed")
        self.take()
        before = self.state()
        self.assertIn("took over", self.at(self.wt2, "stay", "7", session="b", expect=1))
        self.at(self.wt2, "done", "7", "x", session="b", expect=1)
        self.assertEqual(self.state(), before)

    def test_a_dirty_old_worktree_refuses_and_keeps_the_words_for_the_rerun(self):
        with open(os.path.join(self.wt1, "new.txt"), "w") as f:
            f.write("x")
        self.type(f"{WORDS} crashed")
        self.assertIn("new.txt", self.take(expect=1))
        self.assertNotIn("taken_over", self.state())
        self.assertEqual(self.logged(), [])
        self.git("add", "new.txt", cwd=self.wt1)
        self.git("commit", "-q", "-m", "left over", cwd=self.wt1)
        self.take()
        self.assertEqual(self.state()["taken_over"], ["b"])

    def test_a_dirty_new_worktree_refuses_and_keeps_the_words(self):
        mine = os.path.join(self.wt2, "mine.txt")
        with open(mine, "w") as f:
            f.write("x")
        self.type(f"{WORDS} crashed")
        self.assertIn("mine.txt", self.take(expect=1))
        os.remove(mine)
        self.take()
        self.assertEqual(self.state()["taken_over"], ["b"])

    def test_a_deleted_old_worktree_still_moves(self):
        shutil.rmtree(self.wt1)
        self.type(f"{WORDS} crashed")
        self.take()
        self.assertEqual(self.owner()["worktree"], os.path.realpath(self.wt2))

    def test_a_rerun_finishes_a_takeover_cut_off_after_the_branch_moved(self):
        self.git("checkout", "-q", "--detach", cwd=self.wt1)
        self.git("switch", "-q", "7-run", cwd=self.wt2)
        self.type(f"{WORDS} crashed")
        self.take()
        self.assertEqual((self.owner()["worktree"], self.state()["taken_over"]), (os.path.realpath(self.wt2), ["b"]))

    def test_the_words_are_not_spent_when_there_is_nothing_to_take_over(self):
        self.end_stage()
        self.type(f"{WORDS} crashed")
        self.take()
        self.assertEqual(self.logged(), [])
        self.assertNotIn("taken_over", self.state())

    def test_a_takeover_leaves_the_phase_and_is_no_yes_to_the_checkpoint(self):
        waiting = {"phase": "deploy", "status": "waiting"}
        state = {**self.state(), "checkpoint": waiting}
        with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
            json.dump(state, f)
        self.type(f"{WORDS} crashed")
        self.take()
        self.assertEqual((self.state()["phase"], self.state()["stage"]), ("build", "B"))
        self.assertEqual(self.state()["checkpoint"], waiting)
        self.write_handoff(GOOD_HANDOFF.replace("next is build", "next is deploy"))
        argv = jig_binary.as_session(["advance", "7", "deploy", "--skip-diagram", "n/a"], "c")
        r = subprocess.run(argv, cwd=self.wt2, env=self.env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("--approved", r.stdout + r.stderr)
        self.assertEqual(self.state()["phase"], "build")


if __name__ == "__main__":
    unittest.main()
