"""Tests for skills/implement/scripts/stage.py: one session per stage of an implement run."""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
CORE, setUpModule = jig_binary.CORE, jig_binary.setUpModule
STAGE = os.path.join(CORE, "skills", "implement", "scripts", "stage.py")
DRIVE = os.path.join(CORE, "skills", "implement-spec", "scripts", "drive.py")
FIXTURES = os.path.join(CORE, "tests", "fixtures", "diagram", "run")
SETTINGS = {"version": 1, "committed": True, "tracker": {"kind": "github", "tickets": "gh issue view"},
            "checks": "true", "docs": {"glossary": "GLOSSARY.md", "adr": "docs/adr"},
            "runData": "workflow-runs", "verifySkill": "verify-demo"}
ENV = {name: value for name, value in os.environ.items()
       if name not in ("JIG_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID")}
ENV.update(CLAUDECODE="1", JIG_BIN_DIR=jig_binary.FOLDER)


def blocked_on(lock):
    """The pids /proc/locks shows waiting for the flock on this open file."""
    inode = os.fstat(lock.fileno()).st_ino
    with open("/proc/locks") as f:
        return {int(fields[5]) for fields in map(str.split, f)
                if fields[1] == "->" and fields[6].rsplit(":", 1)[1] == str(inode)}

GOOD_HANDOFF = """# 7 handoff: next is build

## Decisions

- Greet by first name.

## Open questions

None.
"""
CRITERIA = "- AC1: `greet` says the name.\n"
PLAN = "# 7 plan\n\n## Changes\n\n| Change | Why |\n|---|---|\n| `greet()` takes a name | AC1 |\n"


class StageBase(unittest.TestCase):
    """A throwaway repository with workflow settings, and helpers to run stage.py in it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        os.makedirs(os.path.join(self.root, ".claude"))
        with open(os.path.join(self.root, ".claude", "workflow.json"), "w") as f:
            json.dump(SETTINGS, f)
        self.runs = os.path.join(self.root, "workflow-runs", "runs")
        self.home = os.path.join(self.root, "home")
        os.makedirs(self.home)
        os.symlink(os.path.join(CORE, "skills"), os.path.join(self.home, "skills"))
        self.env = dict(ENV, CLAUDE_HOME=self.home, WORKFLOW_CORE=os.path.join(self.root, "no-core"),
                        KNOWLEDGE_DIR=os.path.join(self.root, "knowledge"), JIG_RUNS_ROOT=os.path.join(self.root, "jig-runs"),
                        JIG_OVERRIDES_LOG=os.path.join(self.home, "overrides.jsonl"))

    def tearDown(self):
        self.tmp.cleanup()

    def at_build(self):
        """At the build phase in a session that stays, so no handoff was needed to get there."""
        self.ok("stay", "7")
        self.ok("advance", "7", "build")

    def begin(self):
        """Start the run and do what the grill and plan leave behind, so the run may move on."""
        self.ok("start", "7")
        self.ok("knowledge", "7", "src/")
        self.record()

    def record(self, session="s1"):
        """Save the plan file, the agreed criteria and some work done, which a later stage's brief needs."""
        for name, text in (("7-plan.md", PLAN), ("criteria.md", CRITERIA)):
            with open(os.path.join(self.runs, name), "w") as f:
                f.write(text)
        self.ok("criteria", "7", os.path.join(self.runs, "criteria.md"), session=session)
        self.ok("done", "7", "Domain layer: `make test` passes", session=session)

    def command(self, args, repo, session):
        if args[0] in jig_binary.MOVES:
            return jig_binary.as_session(["advance", *args[1:], *jig_binary.MOVES[args[0]]], session)
        return [sys.executable, "-I", STAGE, *args, "--repo", repo, *(["--session", session] if session else [])]

    def stage(self, *args, session="s1"):
        return subprocess.run(self.command(args, self.root, session), cwd=self.root, env=self.env, capture_output=True, text=True)

    def ok(self, *args, session="s1"):
        r = self.stage(*args, session=session)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def refused(self, *args, session="s1"):
        r = self.stage(*args, session=session)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        return r.stderr

    def state(self, ticket="7"):
        with open(os.path.join(self.runs, f"{ticket}-implement.json")) as f:
            return json.load(f)

    def write_handoff(self, text):
        with open(os.path.join(self.runs, "7-handoff.md"), "w") as f:
            f.write(text)

    def handover(self, phase, session="s1"):
        """Write the handoff for <phase>, then advance into it: a new stage needs the handoff first."""
        self.write_handoff(GOOD_HANDOFF.replace("next is build", f"next is {phase}"))
        return self.ok("advance", "7", phase, session=session)


class StartTest(StageBase):
    @unittest.skipUnless(os.path.exists("/proc/locks"), "needs /proc/locks to see who waits for the lock")
    def test_concurrent_session_cost_and_friction_updates(self):
        self.ok("start", "7")
        runs = Path(self.runs)
        transcript = runs / "s1.jsonl"
        transcript.touch()
        retro = Path(CORE) / "skills/retro/scripts"
        commands = [
            [STAGE, "start", "7", "--session", "second"],
            [retro / "cost.py", runs.parent, "7", transcript],
            [retro / "log.py", "add", "7", "Build", "Delay", "Retry"],
        ]
        before = (runs / "7.md").read_text()
        with (runs / "7.log.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            writers = [subprocess.Popen([sys.executable, "-I", *args], cwd=self.root, env=self.env,
                                        stdout=subprocess.DEVNULL) for args in commands]
            pids = {writer.pid for writer in writers}
            deadline = time.time() + 30
            while (blocked_on(lock) != pids and time.time() < deadline
                   and all(writer.poll() is None for writer in writers)):
                time.sleep(0.05)
            self.assertEqual(blocked_on(lock), pids, "every writer waits for the log lock")
            self.assertEqual((runs / "7.md").read_text(), before)
        self.assertEqual([writer.wait(timeout=15) for writer in writers], [0, 0, 0])
        log = (runs / "7.md").read_text()
        self.assertIn("Sessions: s1, second", log)
        self.assertIn("## Cost", log)
        self.assertIn("| Build |  | Delay | Retry |", log)

    def test_start_creates_state_and_friction_log_and_names_the_phase(self):
        out = self.ok("start", "7")
        self.assertEqual(self.state()["phase"], "grill")
        self.assertEqual(self.state()["sessions"], ["s1"])
        self.assertIn("grill", out)
        self.assertIn("stage A", out)
        with open(os.path.join(self.runs, "7.md")) as f:
            log = f.read()
        self.assertIn("Sessions: s1", log)
        self.assertIn("Skill: implement", log)
        self.assertIn("## Friction log", log)

    def test_start_creates_the_log_from_the_retro_template(self):
        self.ok("start", "7")
        with open(os.path.join(self.runs, "7.md")) as f:
            log = f.read()
        self.assertEqual(log, f"# 7: <summary>\n\nStarted: {date.today()}  Repo: {os.path.basename(self.root)}\n"
                         "Sessions: s1\nSkill: implement\n\n## Friction log\n| Step | Type | What happened | Cost |\n"
                         "|---|---|---|---|\n\n## Retro outcome\n| Lesson | Fix went to | Change |\n|---|---|---|\n")

    def test_start_prints_the_unfinished_jobs(self):
        jobs = os.path.join(CORE, "hooks", "jobs.py")
        subprocess.run([sys.executable, "-I", jobs, "add", "Land the audit", "--next", "merge it"],
                       check=True, capture_output=True, env=self.env)
        out = self.ok("start", "7")
        self.assertIn("Land the audit", out)
        self.assertIn("run 7 at its grill phase", out)

    def test_start_in_a_new_session_resumes_and_points_at_the_handoff(self):
        self.begin()
        self.handover("build")
        out = self.ok("start", "7", session="s2")
        self.assertEqual(self.state()["sessions"], ["s1", "s2"])
        self.assertEqual(self.state()["phase"], "build")
        self.assertIn("references/build.md", out)
        self.assertIn("7-handoff.md", out)
        with open(os.path.join(self.runs, "7.md")) as f:
            self.assertIn("Sessions: s1, s2", f.read())

    def test_start_keeps_an_existing_friction_log(self):
        os.makedirs(self.runs)
        with open(os.path.join(self.runs, "7.md"), "w") as f:
            f.write("# 7: started by retro\n\nSessions: s0\n")
        self.begin()
        with open(os.path.join(self.runs, "7.md")) as f:
            text = f.read()
        self.assertIn("started by retro", text)
        self.assertIn("Sessions: s0, s1", text)

    def test_start_says_when_the_branch_differs_from_its_upstream(self):
        env = dict(ENV, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")

        def git(*args):
            subprocess.run(["git", "-C", self.root, *args], check=True, capture_output=True, env=env)
        git("commit", "-q", "--allow-empty", "-m", "work")
        git("branch", "pushed")
        git("branch", "--set-upstream-to=pushed")
        self.assertNotIn("ahead", self.ok("start", "7"))
        git("commit", "-q", "--amend", "--allow-empty", "-m", "work, amended")
        self.assertIn("1 ahead and 1 behind pushed", self.ok("start", "7"))

    def test_start_refuses_in_a_session_whose_stage_ended(self):
        self.begin()
        self.handover("build")
        self.assertIn("fresh session", self.refused("start", "7"))

    def test_needs_a_session_id(self):
        self.assertIn("session", self.refused("start", "7", session=None))

    def test_refuses_a_bad_run_name(self):
        self.refused("start", "../x")


class AdvanceTest(StageBase):
    def test_advance_within_a_stage_keeps_the_session(self):
        self.begin()
        out = self.ok("advance", "7", "plan")
        self.assertIn("same session", out)
        self.assertIn("references/plan.md", out)
        self.assertEqual(self.state()["ended_sessions"], [])

    def test_advance_into_a_new_stage_needs_the_handoff_first_and_keeps_the_session_until_then(self):
        self.begin()
        err = self.refused("advance", "7", "build")
        self.assertIn("write the handoff before this session ends", err)
        self.assertIn("references/handoff.md", err)
        self.assertIn("next is build", err)
        self.assertIn("missing", err)
        self.assertEqual((self.state()["phase"], self.state()["ended_sessions"]), ("grill", []))
        self.write_handoff(GOOD_HANDOFF.replace("next is build", "next is verify"))
        self.assertIn("'next is build'", self.refused("advance", "7", "build"))
        self.assertEqual(self.state()["ended_sessions"], [])

    def test_advance_into_a_new_stage_with_the_handoff_ends_the_session_and_prints_the_brief(self):
        self.begin()
        out = self.handover("build")
        self.assertEqual(self.state()["ended_sessions"], ["s1"])
        self.assertEqual(self.state()["stage"], "B")
        self.assertIn("Handoff OK", out)
        self.assertIn("stage.py start 7", out)
        self.assertIn("7-handoff.md", out)

    def test_the_last_stages_handoff_is_refused(self):
        self.begin()
        self.handover("build")
        self.ok("start", "7", session="s2")
        self.write_handoff(GOOD_HANDOFF.replace("next is build", "next is deploy"))
        when = self.state()["handoff_time"]
        os.utime(os.path.join(self.runs, "7-handoff.md"), (when, when))
        self.assertIn("last stage's handoff", self.refused("advance", "7", "deploy", session="s2"))
        self.assertEqual(self.state()["phase"], "build")
        self.handover("deploy", session="s2")
        self.assertEqual(self.state()["phase"], "deploy")

    def test_looping_back_keeps_the_session(self):
        self.begin()
        self.handover("build")
        self.ok("start", "7", session="s2")
        self.handover("verify", session="s2")
        self.ok("start", "7", session="s3")
        out = self.ok("advance", "7", "build", session="s3")
        self.assertIn("same session", out)
        self.assertNotIn("s3", self.state()["ended_sessions"])
        self.assertEqual(self.state()["phase"], "build")

    def test_the_state_keeps_which_phases_each_session_ran(self):
        self.begin()
        self.ok("advance", "7", "plan")
        self.handover("build")
        self.ok("start", "7", session="s2")
        self.handover("deploy", session="s2")
        self.assertEqual(self.state()["phases_of"], {"s1": ["grill", "plan"], "s2": ["build"]})

    def test_advance_refuses_an_unknown_phase(self):
        self.begin()
        self.refused("advance", "7", "ship")

    def test_advance_refuses_in_a_session_whose_stage_ended(self):
        self.begin()
        self.handover("build")
        self.refused("advance", "7", "deploy")

    def test_advance_without_a_plan_diagram_carries_on(self):
        self.begin()
        self.ok("stay", "7")
        self.ok("advance", "7", "deploy")
        self.assertEqual(self.state()["phase"], "deploy")


class KnowledgeTest(StageBase):
    KNOWLEDGE = os.path.join(CORE, "skills", "knowledge-map", "scripts", "knowledge.py")

    def test_leaving_the_grill_is_refused_until_the_knowledge_check_ran(self):
        self.ok("start", "7")
        self.assertIn("stage.py knowledge 7", self.refused("advance", "7", "plan"))
        self.assertEqual(self.state()["phase"], "grill")
        self.ok("knowledge", "7", "src/a.py")
        self.ok("advance", "7", "plan")
        self.assertEqual(self.state()["phase"], "plan")

    def test_uncovered_paths_ask_for_an_area_to_be_proposed_and_recorded(self):
        self.ok("start", "7")
        out = self.ok("knowledge", "7", "src/a.py", "lib/b.py")
        self.assertIn("treat as new", out)
        self.assertIn("proposing an area", out)
        self.assertIn("record <area> --level new --paths src/a.py,lib/b.py", out)
        self.assertEqual(self.state()["knowledge"], {"paths": ["src/a.py", "lib/b.py"], "new": ["src/a.py", "lib/b.py"]})

    def test_covered_paths_print_the_area_and_ask_for_nothing(self):
        subprocess.run([sys.executable, self.KNOWLEDGE, "--repo", self.root, "record", "Billing", "--level", "can teach",
                        "--evidence", "explained it back", "--paths", "src/"], check=True, env=self.env, capture_output=True)
        self.ok("start", "7")
        out = self.ok("knowledge", "7", "src/a.py")
        self.assertIn("Billing | can teach", out)
        self.assertNotIn("proposing an area", out)
        self.assertEqual(self.state()["knowledge"]["new"], [])

    def test_knowledge_needs_paths(self):
        self.ok("start", "7")
        self.assertIn("paths", self.refused("knowledge", "7"))

    def test_other_commands_refuse_extra_arguments(self):
        self.ok("start", "7")
        self.refused("stay", "7", "src/a.py")


class ReopenTest(StageBase):
    def at_review(self):
        self.begin()
        self.handover("build")
        self.ok("start", "7", session="s2")
        self.handover("deploy", session="s2")
        self.ok("start", "7", session="s3")
        self.handover("review", session="s3")
        self.ok("start", "7", session="s4")

    def test_reopen_needs_the_handoff_first(self):
        self.at_review()
        err = self.refused("reopen", "7", "build", session="s4")
        self.assertIn("acceptance criterion", err)
        self.assertIn("'next is build'", err)
        self.assertEqual(self.state()["phase"], "review")
        self.assertNotIn("s4", self.state()["ended_sessions"])

    def test_reopen_goes_back_and_ends_the_session(self):
        self.at_review()
        self.write_handoff(GOOD_HANDOFF)
        out = self.ok("reopen", "7", "build", session="s4")
        self.assertEqual((self.state()["phase"], self.state()["stage"]), ("build", "B"))
        self.assertIn("s4", self.state()["ended_sessions"])
        self.assertIn("stage.py start 7", out)
        self.refused("start", "7", session="s4")
        self.ok("start", "7", session="s5")

    def test_reopen_ends_a_stay_session_too(self):
        self.at_review()
        self.ok("stay", "7", session="s4")
        self.write_handoff(GOOD_HANDOFF)
        self.ok("reopen", "7", "build", session="s4")
        self.assertIn("s4", self.state()["ended_sessions"])
        self.assertNotIn("s4", self.state()["stay"])

    def test_reopen_refuses_to_go_forward(self):
        self.begin()
        self.assertIn("use advance", self.refused("reopen", "7", "build"))

    def test_reopen_needs_a_phase(self):
        self.begin()
        self.refused("reopen", "7")


class CheckTest(StageBase):
    def test_check_passes_a_good_handoff_and_prints_the_brief(self):
        self.begin()
        self.at_build()
        self.write_handoff(GOOD_HANDOFF)
        out = self.ok("check", "7", session=None)
        self.assertIn("stage.py start 7", out)
        self.assertIn("7-handoff.md", out)

    def test_check_refuses_the_wrong_phase(self):
        self.begin()
        self.at_build()
        self.write_handoff(GOOD_HANDOFF.replace("next is build", "next is verify"))
        self.assertIn("next is build", self.refused("check", "7"))

    def test_check_refuses_a_missing_handoff(self):
        self.begin()
        self.at_build()
        self.assertIn("missing", self.refused("check", "7"))


class RetroNeedsPrTest(StageBase):
    """The retro runs after sign-off: advancing to it needs an open PR, or --no-pr with a reason."""

    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.root, "bin")
        os.makedirs(self.bin)
        self.log = os.path.join(self.root, "overrides.jsonl")
        self.env.update(PATH=self.bin + os.pathsep + self.env["PATH"], JIG_OVERRIDES_LOG=self.log)
        self.begin()
        self.ok("stay", "7")
        self.ok("advance", "7", "review")

    def fake_gh(self, state):
        path = os.path.join(self.bin, "gh")
        with open(path, "w") as f:
            f.write(f"#!/bin/sh\necho {state}\n" if state else "#!/bin/sh\necho 'no pull requests found' >&2\nexit 1\n")
        os.chmod(path, 0o755)

    def test_start_at_review_says_when_the_pr_already_merged(self):
        self.fake_gh("MERGED")
        self.assertIn("PR: MERGED. It merged before review", self.ok("start", "7"))
        self.fake_gh("OPEN")
        self.assertIn("PR: OPEN.", self.ok("start", "7"))
        self.fake_gh(None)
        self.assertIn("PR: none found.", self.ok("start", "7"))

    def test_no_pr_refuses_and_names_the_flag(self):
        self.fake_gh(None)
        self.assertIn("--no-pr", self.refused("advance", "7", "retro"))
        self.assertEqual(self.state()["phase"], "review")

    def test_an_open_or_merged_pr_advances(self):
        for state in ("OPEN", "MERGED"):
            self.fake_gh(state)
            self.ok("advance", "7", "retro")
            self.ok("advance", "7", "review")

    def test_a_merged_pr_that_closes_the_ticket_advances_from_main(self):
        path = os.path.join(self.bin, "gh")
        with open(path, "w") as f:
            f.write('#!/bin/sh\ncase "$1 $2 $3" in\n'
                    '  "issue view 7") echo 12 ;;\n'
                    '  "pr view 12") echo MERGED ;;\n'
                    '  *) echo "no pull requests found for branch main" >&2; exit 1 ;;\nesac\n')
        os.chmod(path, 0o755)
        self.ok("advance", "7", "retro")

    def test_a_pr_on_another_branch_holding_the_runs_head_commit_advances(self):
        path = os.path.join(self.bin, "gh")
        with open(path, "w") as f:
            f.write('#!/bin/sh\ncase "$1 $2" in\n'
                    '  "pr list") case "$*" in *"--search $(git rev-parse HEAD)"*) echo OPEN ;; esac ;;\n'
                    '  *) echo "no pull requests found" >&2; exit 1 ;;\nesac\n')
        os.chmod(path, 0o755)
        self.ok("advance", "7", "retro")

    def test_a_closed_pr_refuses(self):
        self.fake_gh("CLOSED")
        self.assertIn("CLOSED", self.refused("advance", "7", "retro"))

    def test_no_pr_with_a_reason_advances_and_logs_it(self):
        self.fake_gh(None)
        self.ok("advance", "7", "retro", "--no-pr", "docs-only change, no PR")
        with open(self.log) as f:
            entry = json.loads(f.readline())
        self.assertEqual((entry["guard"], entry["rule"], entry["reason"]),
                         ("stage.py", "retro-needs-pr", "docs-only change, no PR"))

    def test_reason_flags_need_a_reason_and_the_right_command(self):
        self.assertIn("needs the reason", self.refused("advance", "7", "retro", "--no-pr", " "))
        self.assertIn("unrecognized arguments", self.refused("finish", "7", "--no-pr", "x"))


class RetroNeedsSignOffTest(StageBase):
    """With a signedOff command set, advancing to the retro also needs it to exit 0 for the run,
    or --not-signed-off with a reason."""

    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.root, "bin")
        os.makedirs(self.bin)
        self.log = os.path.join(self.root, "overrides.jsonl")
        self.env.update(PATH=self.bin + os.pathsep + self.env["PATH"], JIG_OVERRIDES_LOG=self.log)
        self.script("gh", "echo OPEN")
        self.begin()
        self.ok("stay", "7")
        self.ok("advance", "7", "review")

    def script(self, name, body):
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write(f"#!/bin/sh\n{body}\n")
        os.chmod(path, 0o755)

    def sign_off(self, code):
        """Set signedOff to a command that records the run key it gets and exits <code>."""
        self.script("signed-off", f'echo "$1" > "{self.root}/asked"\necho "7 is still in progress" >&2\nexit {code}')
        with open(os.path.join(self.root, ".claude", "workflow.json"), "w") as f:
            json.dump(dict(SETTINGS, signedOff="signed-off"), f)

    def test_without_the_setting_the_pr_is_enough(self):
        self.ok("advance", "7", "retro")

    def test_signed_off_advances_and_passes_the_run_key(self):
        self.sign_off(0)
        self.ok("advance", "7", "retro")
        with open(os.path.join(self.root, "asked")) as f:
            self.assertEqual(f.read().strip(), "7")

    def test_not_signed_off_refuses_with_its_reason_and_the_flag(self):
        self.sign_off(1)
        err = self.refused("advance", "7", "retro")
        self.assertIn("7 is still in progress", err)
        self.assertIn("--not-signed-off", err)
        self.assertEqual(self.state()["phase"], "review")

    def test_not_signed_off_with_a_reason_advances_and_logs_it(self):
        self.sign_off(1)
        self.ok("advance", "7", "retro", "--not-signed-off", "the developer signs off after the retro")
        with open(self.log) as f:
            entry = json.loads(f.readline())
        self.assertEqual((entry["guard"], entry["rule"], entry["reason"]),
                         ("stage.py", "retro-needs-sign-off", "the developer signs off after the retro"))


class FinishTest(StageBase):
    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.root, "overrides.jsonl")
        self.env["JIG_OVERRIDES_LOG"] = self.log

    def at_retro(self):
        self.begin()
        self.ok("stay", "7")
        self.ok("advance", "7", "build")
        self.ok("advance", "7", "retro", "--no-pr", "test run")

    def repo(self, name):
        path = os.path.join(self.root, name)
        env = dict(ENV, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        subprocess.run(["git", "init", "-q", "-b", "main", path], check=True)

        def git(*args):
            subprocess.run(["git", "-C", path, *args], check=True, capture_output=True, env=env)
        git("commit", "-q", "--allow-empty", "-m", "base")
        return path, git

    def test_finish_closes_the_run_when_no_retro_branch_is_open(self):
        self.at_retro()
        core, git = self.repo("core")
        git("branch", "claude/retro-merged")
        self.env["WORKFLOW_CORE"] = core
        self.assertIn("finished", self.ok("finish", "7"))
        self.assertIn("finished", self.state())
        self.assertIn("nothing left", self.ok("start", "7"))

    def test_finish_prints_what_tidy_would_remove_and_still_finishes(self):
        self.at_retro()
        self.env["WORKFLOW_CORE"] = self.repo("core")[0]
        ident = ["-c", "user.email=t@t", "-c", "user.name=t"]
        subprocess.run(["git", *ident, "-C", self.root, "commit", "-q", "--allow-empty", "-m", "base"], check=True)
        subprocess.run(["git", "-C", self.root, "branch", "claude/done"], check=True)
        out = self.ok("finish", "7")
        self.assertIn("branch claude/done: merged", out)
        self.assertIn("finished", self.state())

    def test_finish_refuses_while_a_retro_branch_in_the_core_or_a_pack_is_unmerged(self):
        self.at_retro()
        core, _ = self.repo("core")
        pack, git = self.repo("pack")
        git("checkout", "-q", "-b", "claude/retro-9")
        git("commit", "-q", "--allow-empty", "-m", "fix")
        git("checkout", "-q", "main")
        self.env["WORKFLOW_CORE"] = core
        with open(os.path.join(self.home, "workflow-packs"), "w") as f:
            f.write(pack + "\n")
        err = self.refused("finish", "7")
        self.assertIn("claude/retro-9", err)
        self.assertNotIn("finished", self.state())

    def test_finish_refuses_while_local_main_is_ahead_of_origin(self):
        self.at_retro()
        core, git = self.repo("core")
        git("update-ref", "refs/remotes/origin/main", "main")
        git("commit", "-q", "--allow-empty", "-m", "fix on main, never pushed")
        self.env["WORKFLOW_CORE"] = core
        self.assertIn("1 commit(s) ahead of origin/main", self.refused("finish", "7"))
        self.assertNotIn("finished", self.state())
        git("update-ref", "refs/remotes/origin/main", "main")
        self.assertIn("finished", self.ok("finish", "7"))

    def pack_with_branch(self, branch):
        pack, git = self.repo("pack")
        git("checkout", "-q", "-b", branch)
        git("commit", "-q", "--allow-empty", "-m", "fix")
        git("checkout", "-q", "main")
        with open(os.path.join(self.home, "workflow-packs"), "w") as f:
            f.write(pack + "\n")
        return pack, git

    def test_a_retro_branch_open_before_the_run_started_does_not_block(self):
        self.pack_with_branch("claude/retro-other")
        self.at_retro()
        self.assertIn("finished", self.ok("finish", "7"))

    def test_main_ahead_before_the_run_blocks_only_if_it_grew(self):
        core, git = self.repo("core")
        git("update-ref", "refs/remotes/origin/main", "main")
        git("commit", "-q", "--allow-empty", "-m", "older unpushed fix")
        self.env["WORKFLOW_CORE"] = core
        self.at_retro()
        git("commit", "-q", "--allow-empty", "-m", "this run's fix")
        self.assertIn("(1 when the run started)", self.refused("finish", "7"))
        git("reset", "-q", "--hard", "HEAD~1")
        self.assertIn("finished", self.ok("finish", "7"))

    def test_a_run_without_a_snapshot_checks_branches_named_after_its_ticket(self):
        self.at_retro()
        state = self.state()
        del state["retro_baseline"]
        with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
            json.dump(state, f)
        _, git = self.pack_with_branch("claude/retro-other")
        git("checkout", "-q", "-b", "claude/retro-7-fix")
        git("commit", "-q", "--allow-empty", "-m", "fix")
        git("checkout", "-q", "main")
        err = self.refused("finish", "7")
        self.assertIn("claude/retro-7-fix", err)
        self.assertNotIn("claude/retro-other", err)

    def test_accept_unmerged_finishes_and_logs(self):
        self.at_retro()
        self.pack_with_branch("claude/retro-9")
        self.assertIn("--accept-unmerged", self.refused("finish", "7"))
        self.assertIn("finished", self.ok("finish", "7", "--accept-unmerged", "branch abandoned, ticket raised"))
        with open(self.log) as f:
            rules = [json.loads(line)["rule"] for line in f]
        self.assertIn("retro-fixes-merged", rules)

    def test_finish_refuses_before_the_retro(self):
        self.begin()
        self.assertIn("at grill", self.refused("finish", "7"))


class StayTest(StageBase):
    def test_stay_keeps_the_session_for_the_rest_of_the_run(self):
        self.begin()
        self.handover("build")
        self.ok("stay", "7")
        self.assertEqual(self.state()["ended_sessions"], [])
        out = self.ok("advance", "7", "review")
        self.assertIn("same session", out)
        self.assertEqual(self.state()["ended_sessions"], [])


class ProofTest(StageBase):
    """Advancing to deploy or later waits for a proof diagram that matches the plan diagram."""

    def setUp(self):
        if not shutil.which("node"):
            self.skipTest("node is not installed: the diagram scripts need Node")
        super().setUp()
        self.begin()
        self.ok("stay", "7")
        self.ok("advance", "7", "build")
        self.diagram("plan", "expected.json")

    def diagram(self, which, after):
        extra = ["--kind", "call-tree"] if which == "proof" else []
        return subprocess.run([sys.executable, DRIVE, "diagram", "7", which, os.path.join(FIXTURES, "current.json"),
                               os.path.join(FIXTURES, after), *extra, "--repo", self.root],
                              capture_output=True, text=True, env=ENV)

    def test_a_missing_proof_refuses(self):
        err = self.refused("advance", "7", "deploy")
        self.assertIn("proof diagram", err)
        self.assertEqual(self.state()["phase"], "build")

    def test_a_mismatched_proof_refuses(self):
        self.diagram("proof", "after-mismatch.json")
        err = self.refused("advance", "7", "verify")
        self.assertIn("doesn't match", err)
        self.assertEqual(self.state()["phase"], "build")

    def test_a_matching_proof_advances(self):
        self.assertEqual(self.diagram("proof", "after-match.json").returncode, 0)
        self.ok("advance", "7", "deploy")
        self.assertEqual(self.state()["phase"], "deploy")

    def test_phases_before_deploy_ignore_the_diagram(self):
        self.ok("advance", "7", "plan")
        self.assertEqual(self.state()["phase"], "plan")


if __name__ == "__main__":
    unittest.main()
