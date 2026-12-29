"""Tests for the switch from the Python driver to `jig` (#128): the same writes, and runs that cross it.

tests/fixtures/switch holds what the Python driver and stage.py wrote just before the switch, with {tmp}, {base},
{merged} and the like where a folder or a hash was: `claimed` after `drive.py worktree s1 1`, `spec` a run with one
ticket merged and one running, `ticket` a single-ticket run whose build stage was about to start, and `printed`
what `drive.py status` and `next` said about the bench runs.
"""
import datetime
import json
import os
import re
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_claim  # noqa: E402
import test_drive  # noqa: E402

setUpModule, git = jig_binary.setUpModule, test_drive.git
FIXTURES = os.path.join(jig_binary.CORE, "tests", "fixtures", "switch")
CRITERIA, DONE = "stage.py criteria 7 <file>", "stage.py done 7"


class Switch(test_claim.ClaimRepo):
    """A repository like the fixtures', with the skills and `jig` installed in a home of its own."""

    def setUp(self):
        super().setUp()
        self.runs = os.path.join(self.root, "data", "runs")
        self.home = os.path.join(os.path.dirname(self.root), "home")
        self.skills = jig_binary.install(self.home)
        self.program = os.path.join(self.home, ".jig", "bin", "jig")
        self.env = {k: v for k, v in test_drive.ENV.items() if k not in ("CLAUDE_HOME", "JIG_BIN_DIR")}
        self.env.update(HOME=self.home, WORKFLOW_CORE=os.path.join(self.root, "no-core"))
        self.values = {"tmp": os.path.dirname(self.root), "today": str(datetime.date.today())}

    def start(self, tickets=test_drive.TICKETS, run="s1", **settings):
        self.write(".gitignore", ".claude/workflow-runs/\ndata/\n")
        settings = {"runData": "data", "checks": "true", "worktreeSetup": "", **settings}
        super().start(tickets, run, **settings)

    def as_session(self, session):
        self.env["JIG_SESSION_ID"] = session

    def recorded(self, name):
        """A fixture with its placeholders filled for this repository."""
        with open(os.path.join(FIXTURES, name)) as f:
            text = f.read()

        def value(match):
            return self.values[match[1]][:int(match[2]) if match[2] else None]
        return re.sub(r"\{(\w+)(?::(\d+))?\}", value, text)

    def saved(self, *path):
        with open(os.path.join(*path)) as f:
            return f.read()


class Claimed(Switch):
    def test_a_claim_writes_everything_drive_worktree_wrote(self):
        self.as_session("starter")
        self.start()
        self.as_session("claimer")
        self.claimed("1")
        self.values.update(base=self.tip("main"), tree=self.tip("main^{tree}"))
        started_with = ("startedAt", "settings", "jigVersions", "startCommit", "endCommit", "taskKind", "title")
        claimed = {key: value for key, value in self.state().items() if key not in started_with}
        self.assertEqual(claimed, json.loads(self.recorded("claimed/s1-state.json")))
        self.assertEqual(self.saved(self.runs, "s1-agents.md"), self.recorded("claimed/s1-agents.md"))
        self.assertEqual(json.loads(self.saved(self.home, ".claude", "run-sessions", "claimer.json")),
                         json.loads(self.recorded("claimed/marker.json")))


class SpecRun(Switch):
    """A spec run from each side of the switch, finished through the installed driver."""

    def started_before(self):
        """The repository as the Python driver left it: ticket 1 merged, ticket 2 running in its worktree."""
        self.as_session("starter")
        self.start(run="other")
        base = self.tip("main")
        integration = os.path.join(self.worktrees, "s1-integration")
        git("worktree", "add", "-q", "-b", "claude/s1", integration, base, cwd=self.root)
        self.write("src/model/m.py", "m = 1\n", base=integration, commit=True)
        merged = self.tip("claude/s1")
        git("branch", "claude/s1-1", base, cwd=self.root)
        git("worktree", "add", "-q", os.path.join(self.worktrees, "s1-1"), "claude/s1-1", cwd=self.root)
        git("worktree", "add", "-q", "-b", "claude/s1-2", os.path.join(self.worktrees, "s1-2"), merged, cwd=self.root)
        self.values.update(base=base, merged=merged, tree=self.tip("main^{tree}"),
                           mergedTree=self.tip("claude/s1^{tree}"))
        for name in ("s1-state.json", "s1-agents.md", "s1.md", "s1-1-report.md"):
            self.write(f"data/runs/{name}", self.recorded(f"spec/{name}"))

    def build(self, tid, agent):
        wt = self.state()["tickets"][tid]["worktree"]
        self.ok("started", "s1", tid, "--agent", agent)
        self.write(self.state()["tickets"][tid]["touches"][0] + f"/t{tid}.txt", "x\n", base=wt, commit=True)
        self.jig_ok("report", "s1", tid, self.write(f"r{tid}.md", "AC 1: passes\n\nPASS\n"))
        self.jig_ok("merge", "s1", tid, "--approved")

    def finish(self, left):
        """Build each ticket as `next` offers it, then hand over to stage B and close the steps."""
        while left:
            offered = re.findall(r"^start (\S+):", self.jig_ok("next", "s1"), re.M)
            self.assertTrue(offered, "the run is stuck")
            for tid in offered:
                self.jig_ok("claim", "s1", tid)
            for tid in offered:
                self.build(tid, f"agent-{tid}")
                left.remove(tid)
        self.assertIn("stage A over: every ticket is merged.", self.jig_ok("next", "s1"))
        self.ok("done", "s1", "tickets")
        self.as_session("reviewer")
        self.assertIn("at review (step 7", self.jig_ok("brief", "s1"))
        self.assertIn("[done] tickets", self.jig_ok("status", "s1", "--spec"))
        for step in ("review", "e2e", "grade", "pr"):
            self.ok("done", "s1", step)
        self.ok("cleanup", "s1")
        for step in ("cleanup", "retro"):
            self.ok("done", "s1", step)
        state = self.state()
        self.assertEqual({t["status"] for t in state["tickets"].values()}, {"merged"})
        self.assertEqual(state["sessions"][-1], "reviewer")
        for tid in state["tickets"]:
            path = f"claude/s1:{state['tickets'][tid]['touches'][0]}"
            self.assertTrue(git("ls-tree", path, cwd=self.root), path)

        return state

    def test_one_started_before_the_switch_finishes_after_it(self):
        self.started_before()
        self.as_session("later")
        self.assertIn("running: 2", self.jig_ok("next", "s1"))
        self.build("2", "a2b")
        state = self.finish(["3", "4"])
        self.assertEqual(state["sessions"], ["starter", "claimer", "later", "reviewer"])
        self.assertEqual(state["tickets"]["2"]["agents"], ["a2", "a2b"])
        self.assertEqual(state["notes"][0]["text"], "tell the developer about the form")

    def test_one_started_after_the_switch_finishes(self):
        self.as_session("starter")
        self.start()
        self.finish(["1", "2", "3", "4"])


class TicketRun(Switch):
    """A single-ticket run from each side of the switch, carried to its retro through the installed skill."""

    def setUp(self):
        super().setUp()
        self.env["CLAUDECODE"] = "1"
        self.env["JIG_OVERRIDES_LOG"] = os.path.join(self.home, "overrides.jsonl")
        self.write(".claude/workflow.json", json.dumps(dict(test_drive.SETTINGS, runData="data")))

    def stage(self, session, *args, code=0):
        path = os.path.join(self.skills, "implement", "scripts", "stage.py")
        command = [sys.executable, path, *args, "--session", session]
        env = dict(self.env)
        if args[0] in jig_binary.MOVES:
            command = [self.program, "advance", *args[1:], *jig_binary.MOVES[args[0]]]
            env.update(JIG_SESSION_ID=session, JIG_SKILLS=self.skills)
        r = subprocess.run(command, cwd=self.root, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def write_handoff(self, phase):
        self.write("data/runs/7-handoff.md", f"# 7 handoff: next is {phase}\n\n## Decisions\n\n- Trim in the form.\n\n"
                                             "## Open questions\n\nNone.\n")

    def hand_over(self, session, phase, *extra):
        self.write_handoff(phase)
        self.stage(session, "advance", "7", phase, *extra)

    def finish(self):
        """From the start of the build to the end of the retro, one session per stage."""
        self.stage("builder", "done", "7", "Form layer: tests pass")
        self.hand_over("builder", "review")
        brief = self.stage("reviewer", "start", "7")
        for text in ("- Names are trimmed on save.", "- Form layer: tests pass", "Trim in the form"):
            self.assertIn(text, brief)
        self.write("data/runs/7-review.md", jig_binary.CLEAN_REVIEW)
        self.hand_over("reviewer", "deploy")
        self.stage("verifier", "start", "7")
        self.stage("verifier", "advance", "7", "verify")
        self.stage("verifier", "advance", "7", "retro", "--no-pr", "a test")
        self.assertIn("finished", self.stage("verifier", "finish", "7"))

    def started_before(self, phase="build", stage="B", **left):
        """The run as the old stage.py left it for the session at <phase>, all it settled only in its handoff."""
        for name in ("7-handoff.md", "7.md"):
            self.write(f"data/runs/{name}", self.recorded(f"ticket/{name}"))
        state = json.loads(self.recorded("ticket/7-implement.json"))
        self.write("data/runs/7-implement.json", json.dumps(dict(state, phase=phase, stage=stage, **left)))

    def run_files(self):
        return {name: self.saved(self.runs, name) for name in os.listdir(self.runs) if name != "7-state.lock"}

    def reopen_refused(self, phase, *named, not_named=()):
        """Reopening at <phase> is refused naming <named>, and leaves every file of the run as it was."""
        before = self.run_files()
        refused = self.stage("builder", "reopen", "7", phase, code=1)
        for text in named:
            self.assertIn(text, refused)
        for text in not_named:
            self.assertNotIn(text, refused)
        self.assertEqual(self.run_files(), before)

    def save_criteria(self, session):
        self.stage(session, "criteria", "7", self.write("data/c.md", "- Names are trimmed on save.\n"))

    def save_plan(self):
        self.write("data/runs/7-plan.md", "# 7 plan\n\n## Changes\n\n| # | What |\n|---|---|\n| 1 | Trim in the form |\n")

    def test_reopening_one_started_before_the_switch_asks_for_what_its_old_handoff_held(self):
        self.started_before()
        self.stage("builder", "start", "7")
        self.reopen_refused("plan", CRITERIA, "7-plan.md", DONE)
        self.write_handoff("plan")
        self.reopen_refused("plan", CRITERIA, "7-plan.md", not_named=[DONE])
        self.save_criteria("builder")
        self.reopen_refused("plan", "7-plan.md", not_named=[CRITERIA])
        self.save_plan()
        self.stage("builder", "reopen", "7", "plan")
        brief = self.stage("replanner", "start", "7")
        for text in ("- Names are trimmed on save.", "| 1 | Trim in the form |"):
            self.assertIn(text, brief)

    def test_reopening_after_the_build_asks_for_the_work_done_too(self):
        for phase, stage in (("review", "C"), ("verify", "D")):
            for target in ("grill", "plan", "build"):
                with self.subTest(phase=phase, target=target):
                    self.started_before(phase, stage)
                    self.write_handoff(target)
                    self.reopen_refused(target, CRITERIA, "7-plan.md", DONE)

    def test_the_work_done_is_asked_for_after_the_run_looped_back_to_the_build(self):
        self.started_before(phases_of={"planner": ["grill", "plan"], "verifier": ["verify", "build"]})
        self.stage("builder", "start", "7")
        self.write_handoff("plan")
        self.reopen_refused("plan", CRITERIA, DONE)
        self.save_criteria("builder")
        self.stage("builder", "done", "7", "Form layer: tests pass")
        self.save_plan()
        self.stage("builder", "reopen", "7", "plan")

    def test_one_started_before_the_switch_loses_nothing_and_finishes_after_it(self):
        self.started_before()
        brief = self.stage("builder", "start", "7")
        for text in ("- Names are trimmed on save.", "| 1 | Trim in the form |", "Read the callers: nothing else saves a name.",
                     "Open: is a name of only spaces an error?"):
            self.assertIn(text, brief)
        refused = self.stage("builder", "advance", "7", "review", code=1)
        for text in ("stage.py criteria 7 <file>", "7-plan.md", "stage.py done 7", "a section 'Plan'"):
            self.assertIn(text, refused)
        self.save_plan()
        self.save_criteria("builder")
        self.finish()

    def test_one_started_after_the_switch_finishes(self):
        self.stage("planner", "start", "7")
        self.stage("planner", "knowledge", "7", "src/")
        self.stage("planner", "about", "7", "fix", "Trim names")
        self.save_criteria("planner")
        self.stage("planner", "advance", "7", "plan")
        self.save_plan()
        self.hand_over("planner", "build")
        self.stage("builder", "start", "7")
        self.finish()


if __name__ == "__main__":
    unittest.main()
