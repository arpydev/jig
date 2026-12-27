"""A session frees its ticket run mid-stage (`jig free`), so a new session adopts it with nothing typed."""
import json
import os
import subprocess
import unittest

import jig_binary
import test_stage_owner as owners
from test_stage import CORE, GOOD_HANDOFF, StageBase, setUpModule  # noqa: F401

HOOKS = os.path.join(CORE, "hooks")
WAITING = {"phase": "deploy", "status": "waiting"}


class Free(StageBase):
    """Session b builds in wt1; session c is in its own fresh worktree."""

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
        self.record("b")
        self.write_handoff(GOOD_HANDOFF)

    def free(self, session="b", expect=0, *extra):
        r = subprocess.run(jig_binary.as_session(["free", "7", *extra], session), cwd=self.wt1, env=self.env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode == 0, expect == 0, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def guarded(self, session, tool, **tool_input):
        argv, env = jig_binary.guard(HOOKS, "stage-guard", self.env)
        event = dict(hook_event_name="PreToolUse", tool_name=tool, tool_input=tool_input, session_id=session,
                     cwd=self.wt1)
        r = subprocess.run(argv, input=json.dumps(event), capture_output=True, text=True, check=True, env=env)
        return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecisionReason"] if r.stdout else None

    def set_state(self, **changes):
        state = {**self.state(), **changes}
        with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
            json.dump(state, f)

    def test_it_moves_nothing_and_is_no_yes(self):
        self.set_state(checkpoint=WAITING)
        before = self.state()
        out = self.free()
        self.assertIn("stage.py start 7", out)
        state = self.state()
        for key in ("phase", "stage", "checkpoint"):
            self.assertEqual(state[key], before[key], key)
        self.assertIn("b", state["ended_sessions"])
        self.assertEqual(state["freed"], ["b"])

    def test_a_new_session_adopts_it_with_nothing_typed_and_sees_what_is_done(self):
        self.free()
        out = self.at(self.wt2, "start", "7", session="c")
        self.assertIn("Domain layer: `make test` passes", out)
        self.assertEqual(self.owner()["worktree"], os.path.realpath(self.wt2))
        self.assertNotIn("taken_over", self.state())

    def test_without_it_a_second_session_is_refused_and_told_to_free(self):
        out = self.at(self.wt2, "start", "7", session="c", expect=1)
        self.assertIn("hasn't ended", out)
        self.assertIn("jig free 7", out)

    def test_a_freed_session_only_hands_over_even_if_it_was_told_to_stay(self):
        self.at(self.wt1, "stay", "7", session="b")
        self.free()
        self.assertNotIn("b", self.state()["stay"])
        handoff = os.path.join(self.runs, "7-handoff.md")
        allowed = [("Read", {"file_path": handoff}), ("Write", {"file_path": handoff}),
                   ("Edit", {"file_path": os.path.join(self.runs, "7.md")}),
                   *(("Bash", {"command": c}) for c in ("~/.jig/bin/jig advance 7 --check", "jig implement 7"))]
        stage = "python3 ~/.claude/skills/implement/scripts/stage.py"
        refused = [("Edit", {"file_path": os.path.join(self.wt1, "a.py")}), ("Read", {"file_path": self.wt1}),
                   *(("Bash", {"command": c}) for c in (
                       f"{stage} stay 7", f"{stage} done 7 x", "jig advance 7 deploy --approved", "jig triage 7",
                       "jig implement 8", "git push", "gh pr create", "git commit -m x"))]
        for tool, given in allowed:
            self.assertIsNone(self.guarded("b", tool, **given), f"{tool} {given}")
        for tool, given in refused:
            self.assertIn("freed", self.guarded("b", tool, **given) or "", f"{tool} {given}")

    def test_no_stay_or_change_brings_a_freed_session_back_with_the_hooks_off(self):
        self.free()
        before = self.state()
        self.assertIn("freed", self.at(self.wt1, "stay", "7", session="b", expect=1))
        self.at(self.wt1, "done", "7", "x", session="b", expect=1)
        self.free(expect=1)
        self.assertEqual(self.state(), before)

    def test_only_the_holder_can_free_its_own_hold(self):
        before = self.state()
        self.assertIn("doesn't hold", self.free("stranger", expect=1))
        self.assertEqual(self.state(), before)
        for command in ("JIG_SESSION_ID=b jig free 7", "env CLAUDE_CODE_SESSION_ID=b ~/.jig/bin/jig free 7"):
            self.assertIn("its own", self.guarded("c", "Bash", command=command) or "", command)
        self.assertIsNone(self.guarded("b", "Bash", command="~/.jig/bin/jig free 7"))

    def test_uncommitted_changes_refuse(self):
        with open(os.path.join(self.wt1, "new.txt"), "w") as f:
            f.write("x")
        before = self.state()
        self.assertIn("new.txt", self.free(expect=1))
        self.assertEqual(self.state(), before)

    def test_a_handoff_not_updated_for_this_stage_refuses(self):
        self.set_state(handoff_time=os.path.getmtime(os.path.join(self.runs, "7-handoff.md")))
        before = self.state()
        self.assertIn("last stage's handoff", self.free(expect=1))
        self.write_handoff(GOOD_HANDOFF.replace("next is build", "next is deploy"))
        os.utime(os.path.join(self.runs, "7-handoff.md"), (before["handoff_time"] + 5,) * 2)
        self.assertIn("next is build", self.free(expect=1))
        os.remove(os.path.join(self.runs, "7-handoff.md"))
        self.free(expect=1)
        self.assertEqual(self.state(), before)


if __name__ == "__main__":
    unittest.main()
