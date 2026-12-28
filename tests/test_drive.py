import datetime
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
from jig_binary import BINARY, CORE, FOLDER, Commands, setUpModule  # noqa: E402, F401
DRIVE = os.path.join(CORE, "skills", "implement-spec", "scripts", "drive.py")
FIXTURES = os.path.join(CORE, "tests", "fixtures", "diagram", "run")
SETTINGS = {"version": 1, "committed": True, "tracker": {"kind": "github", "tickets": "gh issue view"},
            "checks": "test ! -e broken", "docs": {"glossary": "GLOSSARY.md", "adr": "docs/adr"},
            "runData": ".claude/workflow-runs", "verifySkill": "verify-demo", "implementers": 2,
            "worktreeSetup": "echo \"$MAIN\" > setup-ran"}
TICKETS = [
    {"id": "1", "title": "Model", "blockedBy": [], "touches": ["src/model"]},
    {"id": "2", "title": "Form", "blockedBy": [], "touches": ["src/form"]},
    {"id": "3", "title": "Form again", "blockedBy": [], "touches": ["src/form/field.py"]},
    {"id": "4", "title": "Page", "blockedBy": ["1"], "touches": ["src/page"]},
]
ENV = {name: value for name, value in os.environ.items() if name not in ("JIG_SESSION_ID", "CLAUDE_CODE_SESSION_ID")}
ENV.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t", JIG_BIN_DIR=FOLDER,
           JIG_SKILLS=os.path.join(CORE, "skills"))


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True, env=ENV).stdout.strip()


class RunRepo(Commands, unittest.TestCase):
    """A throwaway repository with workflow settings, and helpers to drive a run in it."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = dict(ENV)
        self.root = os.path.join(os.path.realpath(self.tmp.name), "repo")
        self.worktrees = self.root + "-worktrees"
        git("init", "-q", "-b", "main", self.root, cwd=self.tmp.name)
        self.write(".claude/workflow.json", json.dumps(SETTINGS), commit=True)
        self.write(".gitignore", ".claude/workflow-runs/\nsetup-ran\n", commit=True)
        self.tickets = self.write("tickets.json", json.dumps(TICKETS), commit=False)
        self.runs = os.path.join(self.root, ".claude", "workflow-runs", "runs")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel, text, base=None, commit=False):
        p = os.path.join(base or self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        if commit:
            git("add", rel, cwd=base or self.root)
            git("commit", "-q", "-m", f"change {rel}", cwd=base or self.root)
        return p

    def drive(self, *args):
        return subprocess.run([sys.executable, DRIVE, *jig_binary.with_facts(args), "--repo", self.root], capture_output=True, text=True, env=self.env)

    def ok(self, *args):
        r = self.drive(*args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def state(self):
        with open(os.path.join(self.runs, "s1-state.json")) as f:
            return json.load(f)

    def started_ticket(self, tid, text="x = 1\n", rel=None):
        self.jig_ok("claim", "s1", tid)
        wt = self.state()["tickets"][tid]["worktree"]
        self.write(rel or f"src/t{tid}.py", text, base=wt, commit=True)
        report = self.write(f"report-{tid}.md", "AC 1: test_x passes\n\n**PASS**\n")
        self.jig_ok("report", "s1", tid, report)
        return wt


class DriveTest(RunRepo):
    def test_tickets_file_problems_are_all_reported(self):
        bad = [{"id": "1", "title": "a", "blockedBy": ["2"]}, {"id": "2", "title": "b", "blockedBy": ["1"]},
               {"id": "3", "title": "c", "blockedBy": ["9"]}, {"id": "3", "title": "d"}]
        r = self.drive("tickets", "--check", self.write("bad.json", json.dumps(bad)))
        self.assertEqual(r.returncode, 1)
        self.assertIn("listed twice", r.stderr)
        self.assertIn("unknown ticket 9", r.stderr)
        cyc = [{"id": "1", "title": "a", "blockedBy": ["2"]}, {"id": "2", "title": "b", "blockedBy": ["1"]}]
        self.assertIn("blocking cycle", self.drive("tickets", "--check", self.write("c.json", json.dumps(cyc))).stderr)
        self.assertIn("ok: 4 tickets", self.ok("tickets", "--check", self.tickets))

    def test_brief_names_the_next_pending_step_for_a_fresh_session(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.assertIn("run s1 at tickets (step 4-6", self.jig_ok("brief", "s1"))
        self.ok("done", "s1", "tickets")
        self.ok("done", "s1", "review")
        out = self.jig_ok("brief", "s1")
        self.assertIn("run s1 at e2e (step 7", out)
        self.assertIn("drive.py join s1`, then `~/.jig/bin/jig status s1 --spec`", out)

    def test_note_survives_concurrent_worktree_creation(self):
        setup = 'if [ "${PWD##*/}" = s1-1 ]; then touch "$MAIN/ready" && read release; fi'
        self.write(".claude/workflow.json", json.dumps(dict(SETTINGS, worktreeSetup=setup)), commit=True)
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        cmd = [sys.executable, DRIVE]
        with subprocess.Popen([BINARY, "claim", "s1", "1"], cwd=self.root, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=ENV) as create:
            try:
                deadline = time.monotonic() + 10
                while not os.path.exists(os.path.join(self.root, "ready")):
                    self.assertIsNone(create.poll())
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.01)
                with subprocess.Popen(cmd + ["note", "s1", "open", "review", "--repo", self.root], stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, env=ENV) as note:
                    try:
                        note.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        pass
                    _, err = create.communicate(b"go\n", timeout=10)
                    self.assertEqual(create.returncode, 0, err)
                    _, err = note.communicate(timeout=10)
                    self.assertEqual(note.returncode, 0, err)
            finally:
                if create.poll() is None:
                    create.kill()
        state = self.state()
        self.assertEqual(state["tickets"]["1"]["status"], "running")
        self.assertIn({"kind": "open", "text": "review"}, state.get("notes", []))

    def test_worktree_refuses_when_all_implementers_are_busy(self):
        self.write(".claude/workflow.json", json.dumps(dict(SETTINGS, implementers=1)), commit=True)
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.jig_ok("claim", "s1", "1")
        self.assertNotIn("start 2:", self.jig_ok("next", "s1"))
        self.assertNotEqual(self.jig("claim", "s1", "2").returncode, 0)
        self.assertEqual(self.state()["tickets"]["2"]["status"], "pending")
        self.assertFalse(os.path.exists(os.path.join(self.worktrees, "s1-2")))

    def test_next_respects_blockers_overlap_and_the_cap(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.assertEqual(git("rev-parse", "claude/s1", cwd=self.root), git("rev-parse", "main", cwd=self.root))
        out = self.jig_ok("next", "s1")
        self.assertEqual(re.findall(r"^start (\d+)", out, re.M), ["1", "2"])
        self.jig_ok("claim", "s1", "2")
        out = self.jig_ok("next", "s1")
        self.assertEqual(re.findall(r"^start (\d+)", out, re.M), ["1"])
        self.assertNotEqual(self.jig("claim", "s1", "3").returncode, 0)
        self.assertNotEqual(self.jig("claim", "s1", "4").returncode, 0)

    def test_a_ticket_with_no_areas_runs_alone(self):
        tickets = [{"id": "1", "title": "a"}, {"id": "2", "title": "b", "touches": ["x"]}]
        self.ok("start", "s1", "--tickets", self.write("t.json", json.dumps(tickets)), "--base", "main")
        self.assertEqual(re.findall(r"^start (\d+)", self.jig_ok("next", "s1"), re.M), ["1"])

    def test_worktree_is_cut_from_the_integration_tip_and_set_up(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.jig_ok("claim", "s1", "1")
        t = self.state()["tickets"]["1"]
        with open(os.path.join(t["worktree"], "setup-ran")) as f:
            self.assertEqual(f.read().strip(), self.root)
        self.assertEqual(git("rev-parse", "HEAD", cwd=t["worktree"]), git("rev-parse", "claude/s1", cwd=self.root))
        self.ok("started", "s1", "1", "--agent", "abc123")
        self.ok("started", "s1", "--work", "Review fixes", "--agent", "def456")
        with open(os.path.join(self.runs, "s1-agents.md")) as f:
            agents = f.read()
        self.assertIn("| 1 Model | claude/s1-1 | abc123 |", agents)
        self.assertIn("| Review fixes | def456 |", agents)

    def test_level_0_merge_waits_for_approval_then_squashes(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        wt = self.started_ticket("1")
        self.write("src/t1b.py", "y = 2\n", base=wt, commit=True)
        r = self.jig("merge", "s1", "1")
        self.assertEqual(r.returncode, 3)
        self.assertIn("--approved", r.stderr)
        self.assertEqual(self.state()["tickets"]["1"]["status"], "pass")
        self.jig_ok("merge", "s1", "1", "--approved")
        log = git("log", "--format=%s", "claude/s1", cwd=self.root).splitlines()
        self.assertEqual(log, ["Model (#1)", "change .gitignore", "change .claude/workflow.json"])
        t = self.state()["tickets"]["1"]
        self.assertEqual(t["merged"], git("rev-parse", "claude/s1", cwd=self.root))
        self.assertIn("start 4", self.jig_ok("next", "s1"))
        self.assertFalse(os.path.exists(os.path.join(self.runs, "s1-decisions.md")))

    def test_level_1_merges_without_asking_and_logs_the_decision(self):
        self.write(".claude/workflow-runs/grades.md", "**Current autonomy level: 1.**\n")
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.started_ticket("1")
        self.jig_ok("merge", "s1", "1")
        with open(os.path.join(self.runs, "s1-decisions.md")) as f:
            self.assertIn("passed the merge checkpoint without asking: merge 1. Why: autonomy level 1", f.read())
        self.assertEqual(self.ok("gate", "s1", "pr-ready", "--what", "x").strip(), "wait")

    def test_issues_twice_then_blocked_and_dependents_leave_the_frontier(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.jig_ok("claim", "s1", "1")
        issues = self.write("r.md", "AC 2 unmet\nISSUES\n")
        self.jig_ok("report", "s1", "1", issues)
        self.jig_ok("report", "s1", "1", issues)
        self.assertEqual(self.state()["tickets"]["1"]["status"], "issues")
        self.jig_ok("report", "s1", "1", issues)
        self.assertEqual(self.state()["tickets"]["1"]["status"], "blocked")
        out = self.jig_ok("next", "s1")
        self.assertIn("blocked by a blocked ticket: 4", out)
        self.assertNotIn("start 4", out)

    def test_a_report_without_a_result_line_is_blocked(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.jig_ok("claim", "s1", "2")
        self.jig_ok("report", "s1", "2", self.write("r.md", "All done, I think.\n"))
        self.assertIn("not PASS, ISSUES or BLOCKED", self.state()["tickets"]["2"]["blockedWhy"])

    def test_a_conflict_asks_for_a_merger_and_leaves_the_integration_branch_clean(self):
        tickets = [{"id": "1", "title": "a", "touches": ["a"]}, {"id": "2", "title": "b", "touches": ["b"]}]
        self.ok("start", "s1", "--tickets", self.write("t.json", json.dumps(tickets)), "--base", "main")
        self.started_ticket("1", "one\n", rel="shared.txt")
        self.started_ticket("2", "two\n", rel="shared.txt")
        self.jig_ok("merge", "s1", "1", "--approved")
        r = self.jig("merge", "s1", "2", "--approved")
        self.assertEqual(r.returncode, 2)
        self.assertIn("merger needed", r.stderr)
        integ = self.state()["worktree"]
        self.assertEqual(git("status", "--porcelain", cwd=integ), "")
        self.assertIn("merger needed: 2", self.jig_ok("next", "s1"))

    def test_failing_checks_after_a_merge_undo_it(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.started_ticket("1", "bad\n", rel="broken")
        before = git("rev-parse", "claude/s1", cwd=self.root)
        r = self.jig("merge", "s1", "1", "--approved")
        self.assertEqual(r.returncode, 1)
        self.assertIn("merge was undone", r.stderr)
        self.assertEqual(git("rev-parse", "claude/s1", cwd=self.root), before)
        self.assertEqual(self.state()["tickets"]["1"]["status"], "issues")
        self.assertTrue(os.path.exists(os.path.join(self.runs, "s1-checks-integration.log")))

    def test_skips_need_a_reason_and_status_lists_every_step(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.assertNotEqual(self.drive("skip", "s1", "explore", "--reason", " ").returncode, 0)
        self.ok("skip", "s1", "explore", "--reason", "tickets name the code")
        self.ok("decide", "s1", "kept the auto-match", "--why", "the developer asked")
        out = self.jig_ok("status", "s1", "--spec")
        self.assertIn("[skipped] explore, step 2: exploration subagent (optional): tickets name the code", out)
        self.assertIn("[pending] grade", out)
        self.assertIn("[pending] retro, step 10: the retro", out)
        self.assertNotEqual(self.drive("cleanup", "s1").returncode, 0)

    def test_stage_a_ends_when_every_ticket_is_merged_or_blocked(self):
        tickets = [{"id": "1", "title": "a", "touches": ["a"]}, {"id": "2", "title": "b", "blockedBy": ["1"]}]
        self.ok("start", "s1", "--tickets", self.write("t.json", json.dumps(tickets)), "--base", "main")
        self.assertNotIn("stage A over", self.jig_ok("next", "s1"))
        self.jig_ok("claim", "s1", "1")
        self.jig_ok("report", "s1", "1", self.write("r.md", "BLOCKED\n"))
        out = self.jig_ok("next", "s1")
        self.assertIn("stage A over", out)
        self.assertIn("fresh session", out)

    def test_cleanup_removes_worktrees_and_keeps_branches(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        wt = self.started_ticket("1")
        self.jig_ok("merge", "s1", "1", "--approved")
        self.ok("done", "s1", "grade")
        os.remove(os.path.join(wt, "setup-ran"))
        self.ok("cleanup", "s1")
        self.assertFalse(os.path.isdir(wt))
        self.assertTrue(git("branch", "--list", "claude/s1-1", cwd=self.root))


    # Fixes from the step 7 comparison.

    def test_start_sets_up_the_integration_worktree(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        with open(os.path.join(self.state()["worktree"], "setup-ran")) as f:
            self.assertEqual(f.read().strip(), self.root)

    def test_a_pass_waiting_for_approval_holds_no_implementer_slot(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.started_ticket("1")
        self.started_ticket("2", rel="src/form/a.py")
        self.assertEqual([t["status"] for t in self.state()["tickets"].values()][:2], ["pass", "pass"])
        # Both slots are free, but 3 overlaps 2 (still unmerged) and 4 waits for 1.
        self.assertEqual(re.findall(r"^start (\d+)", self.jig_ok("next", "s1"), re.M), [])
        self.jig_ok("merge", "s1", "1", "--approved")
        self.assertEqual(re.findall(r"^start (\d+)", self.jig_ok("next", "s1"), re.M), ["4"])

    def test_tickets_check_warns_about_missing_and_empty_touches(self):
        self.write("src/model/m.py", "", commit=True)
        tickets = [{"id": "1", "title": "a", "touches": ["src/model"]}, {"id": "2", "title": "b"},
                   {"id": "3", "title": "c", "touches": ["the recipe form"]}]
        out = self.ok("tickets", "--check", self.write("w.json", json.dumps(tickets)))
        self.assertNotIn("ticket 1", out)
        self.assertIn("warning: ticket 2 has no touches", out)
        self.assertIn("warning: ticket 3 touches the recipe form, which isn't a path", out)
        self.assertIn("ok: 3 tickets", out)

    def test_start_begins_the_friction_log_once(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        path = os.path.join(self.runs, "s1.md")
        with open(path) as f:
            log = f.read()
        with open(os.path.join(self.runs, "s1-state.json")) as f:
            sessions = ", ".join(json.load(f)["sessions"])
        self.assertEqual(log, f"""# s1: <summary>

Started: {datetime.date.today()}  Repo: {os.path.basename(self.root)}
Sessions: {sessions}
Skill: implement-spec

## Friction log
| Step | Type | What happened | Cost |
|---|---|---|---|

## Retro outcome
| Lesson | Fix went to | Change |
|---|---|---|
""")

    def test_start_waits_for_the_run_log_lock_before_writing_the_friction_log(self):
        os.makedirs(self.runs)
        path = os.path.join(self.runs, "s1.md")
        with open(os.path.join(self.runs, "s1.log.lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            starter = subprocess.Popen([sys.executable, DRIVE, "start", "s1", "--tickets", self.tickets,
                                        "--base", "main", *jig_binary.FACTS, "--repo", self.root],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=ENV)
            deadline = time.time() + 30
            while not os.path.exists(os.path.join(self.runs, "s1-state.json")) and time.time() < deadline:
                time.sleep(0.05)
            time.sleep(0.5)
            self.assertIsNone(starter.poll())
            self.assertFalse(os.path.exists(path))
            with open(path, "w") as f:
                f.write("# s1: written by another session\n")
        self.assertEqual(starter.wait(timeout=30), 0)
        with open(path) as f:
            self.assertEqual(f.read(), "# s1: written by another session\n")

    def test_notes_reach_status_by_kind(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.ok("note", "s1", "pr", "https://example.test/pr/1")
        self.ok("note", "s1", "ships", "run the migration in production")
        self.assertNotEqual(self.drive("note", "s1", "lunch", "x").returncode, 0)
        self.assertNotEqual(self.drive("note", "s1", "open", " ").returncode, 0)
        out = self.jig_ok("status", "s1", "--spec")
        self.assertIn("Draft PR:\n  - https://example.test/pr/1", out)
        self.assertIn("Ships with:\n  - run the migration in production", out)
        self.assertNotIn("Open items", out)


class RetroLeversTest(RunRepo):
    """The levers added after run 26-27: base check, red runs, kept records, the empty friction log."""

    def test_start_stops_when_the_base_already_fails_its_checks(self):
        self.write("broken", "x\n", commit=True)
        r = self.drive("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.assertEqual(r.returncode, 1)
        self.assertIn("the base fails its checks", r.stderr)
        self.assertNotIn("--bootstrap", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.runs, "s1-state.json")))
        integ = os.path.join(self.worktrees, "s1-integration")
        git("rm", "-q", "broken", cwd=integ)
        git("commit", "-q", "-m", "fix the base", cwd=integ)
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.assertEqual(self.state()["branch"], "claude/s1")

    def test_accept_base_failure_starts_on_a_failing_base_and_logs_the_reason(self):
        self.write("broken", "x\n", commit=True)
        self.assertIn("--accept-base-failure", self.drive("start", "s1", "--tickets", self.tickets,
                                                          "--base", "main").stderr)
        overrides = os.path.join(self.root, "overrides.jsonl")
        r = subprocess.run([sys.executable, DRIVE, "start", "s1", *jig_binary.FACTS, "--tickets", self.tickets, "--base", "main",
                            "--accept-base-failure", "flaky lint on main, fixed elsewhere", "--repo", self.root],
                           capture_output=True, text=True, env=dict(ENV, JIG_OVERRIDES_LOG=overrides))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.state()["passedTrees"], [], "a failing base is never recorded as passed")
        with open(os.path.join(self.runs, "s1-decisions.md")) as f:
            self.assertIn("flaky lint on main", f.read())
        with open(overrides) as f:
            entry = json.loads(f.readline())
        self.assertEqual((entry["guard"], entry["rule"]), ("drive.py", "base-must-pass"))
        self.assertEqual(entry["reason"], "flaky lint on main, fixed elsewhere")

    def test_accept_base_failure_and_bootstrap_are_refused_together(self):
        r = self.drive("start", "s1", "--tickets", self.tickets, "--base", "main", "--bootstrap", "1",
                       "--accept-base-failure", "x")
        self.assertEqual(r.returncode, 1)
        self.assertIn("don't go together", r.stderr)

    def test_a_red_run_must_fail_and_report_warns_without_one_before_the_code(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.jig_ok("claim", "s1", "1")
        wt = self.state()["tickets"]["1"]["worktree"]
        r = self.drive("red", "s1", "1", "--", "true")
        self.assertEqual(r.returncode, 1)
        self.assertIn("the tests pass", r.stderr)
        self.write("tests/test_model.py", "assert False\n", base=wt, commit=True)
        self.ok("red", "s1", "1", "--", "false")
        self.write("src/model.py", "x = 1\n", base=wt, commit=True)
        out = self.jig_ok("report", "s1", "1", self.write("r1.md", "**PASS**\n"))
        self.assertNotIn("no red run", out)
        self.jig_ok("claim", "s1", "2")
        wt2 = self.state()["tickets"]["2"]["worktree"]
        self.write("src/form.py", "x = 1\n", base=wt2, commit=True)
        self.ok("red", "s1", "2", "--", "false")
        out = self.jig_ok("report", "s1", "2", self.write("r2.md", "**PASS**\n"))
        self.assertIn("warning: no red run before the code changed", out)

    def test_red_ignores_test_runner_and_package_config_but_not_source(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.jig_ok("claim", "s1", "1")
        wt = self.state()["tickets"]["1"]["worktree"]
        for rel in ("package.json", "pnpm-workspace.yaml", "tsconfig.json", "vitest.config.ts",
                    "packages/a/package.json", "packages/a/tsconfig.build.json", "pyproject.toml", "conftest.py"):
            self.write(rel, "{}\n", base=wt)
        self.write("tests/test_model.py", "assert False\n", base=wt)
        out = self.ok("red", "s1", "1", "--", "false")
        self.assertNotIn("doesn't count as test-first", out)
        self.write("src/model.py", "x = 1\n", base=wt)
        out = self.ok("red", "s1", "1", "--", "false")
        self.assertIn("doesn't count as test-first", out)
        self.assertEqual([x["beforeCode"] for x in self.state()["tickets"]["1"]["red"]], [True, False])

    def test_report_and_keep_copy_records_into_the_runs_folder(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.jig_ok("claim", "s1", "1")
        elsewhere = tempfile.mkdtemp(dir=self.root)
        self.jig_ok("report", "s1", "1", self.write("report.md", "**PASS**\n", base=elsewhere))
        kept = os.path.join(self.runs, "s1-1-report.md")
        self.assertTrue(os.path.exists(kept))
        self.assertEqual(self.state()["tickets"]["1"]["report"], kept)
        out = self.ok("keep", "s1", self.write("review.md", "raw\n", base=elsewhere),
                      self.write("s1-27-grade.md", "B\n", base=elsewhere))
        self.assertTrue(os.path.exists(os.path.join(self.runs, "s1-review.md")))
        self.assertTrue(os.path.exists(os.path.join(self.runs, "s1-27-grade.md")))
        self.assertIn("s1-review.md", out)
        self.assertNotEqual(self.drive("keep", "s1", os.path.join(elsewhere, "missing.md")).returncode, 0)

    def test_done_warns_when_the_friction_log_is_empty(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.assertIn("friction log", self.ok("done", "s1", "tickets"))
        log = os.path.join(self.runs, "s1.md")
        with open(log) as f:
            text = f.read()
        with open(log, "w") as f:
            f.write(text.replace("|---|---|---|---|\n", "|---|---|---|---|\n| tickets | Stall | x | y |\n", 1))
        self.assertNotIn("friction log", self.ok("done", "s1", "review"))
        self.assertNotIn("friction log", self.ok("done", "s1", "e2e"))


class SpeedupsTest(RunRepo):
    """The levers from the run-time study of 26-27: tree cache, touches, shared index files, branch cleanup."""

    def test_checks_skip_a_tree_that_already_passed_and_rerun_on_any_change(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.started_ticket("1")
        self.assertNotIn("already passed", self.jig_ok("checks", "s1", "1"))
        self.assertIn("already passed", self.jig_ok("checks", "s1", "1"))
        self.assertIn("already passed", self.jig_ok("merge", "s1", "1", "--approved"))
        self.assertIn("already passed", self.jig_ok("checks", "s1"))
        integ = self.state()["worktree"]
        self.write("broken", "x\n", base=integ)
        r = self.jig("checks", "s1")
        self.assertEqual(r.returncode, 1, "an uncommitted change is checked, not skipped")
        git("add", "broken", cwd=integ)
        git("commit", "-q", "-m", "break", cwd=integ)
        self.assertEqual(self.jig("checks", "s1").returncode, 1, "a failing tree is never recorded as passed")
        self.assertEqual(self.jig("checks", "s1").returncode, 1)

    def test_tickets_check_warns_about_bare_shared_folders_and_index_files(self):
        for rel in ("tests/test_a.py", "docs/a.md", "README.md", "GLOSSARY.md", "src/a.py"):
            self.write(rel, "x\n", commit=True)
        tickets = [{"id": "1", "title": "a", "touches": ["src", "tests/test_a.py"]},
                   {"id": "2", "title": "b", "touches": ["src", "tests", "docs", "README.md", "GLOSSARY.md"]}]
        out = self.ok("tickets", "--check", self.write("w.json", json.dumps(tickets)))
        self.assertNotIn("ticket 1", out)
        for p in ("tests", "docs"):
            self.assertIn(f"warning: ticket 2 touches the whole {p} folder", out)
        for p in ("README.md", "GLOSSARY.md"):
            self.assertIn(f"warning: ticket 2 touches {p}, a shared index file", out)

    def test_tickets_sharing_only_readme_or_glossary_run_in_parallel(self):
        tickets = [{"id": "1", "title": "a", "touches": ["a", "README.md"]},
                   {"id": "2", "title": "b", "touches": ["b", "README.md", "GLOSSARY.md"]},
                   {"id": "3", "title": "c", "touches": ["GLOSSARY.md"]},
                   {"id": "4", "title": "d", "touches": ["a/x.py"]}]
        self.ok("start", "s1", "--tickets", self.write("t.json", json.dumps(tickets)), "--base", "main")
        self.write(".claude/workflow.json", json.dumps(dict(SETTINGS, implementers=4)), commit=True)
        self.assertEqual(re.findall(r"^start (\d+)", self.jig_ok("next", "s1"), re.M), ["1", "2", "3"])
        self.started_ticket("1", "one\n", rel="README.md")
        self.started_ticket("2", "two\n", rel="README.md")
        self.jig_ok("merge", "s1", "1", "--approved")
        r = self.jig("merge", "s1", "2", "--approved")
        self.assertEqual(r.returncode, 2)
        self.assertIn("merger needed for 2 in README.md", r.stderr)

    def test_cleanup_branches_deletes_merged_ticket_branches_and_the_merged_integration_branch(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.started_ticket("1")
        self.started_ticket("2", rel="src/form/a.py")
        self.jig_ok("merge", "s1", "1", "--approved")
        self.ok("done", "s1", "grade")
        out = self.ok("cleanup", "s1", "--branches")
        branches = git("branch", "--list", "claude/*", "--format=%(refname:short)", cwd=self.root).split()
        self.assertEqual(sorted(branches), ["claude/s1", "claude/s1-2"], "unmerged ticket and PR branches stay")
        self.assertIn("claude/s1 isn't merged into main", out)
        git("merge", "-q", "--no-ff", "-m", "Merge pull request", "claude/s1", cwd=self.root)
        self.ok("cleanup", "s1", "--branches")
        branches = git("branch", "--list", "claude/*", "--format=%(refname:short)", cwd=self.root).split()
        self.assertEqual(branches, ["claude/s1-2"])

    def test_cleanup_branches_deletes_a_squash_merged_integration_branch_after_main_moves_on(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.started_ticket("1")
        self.jig_ok("merge", "s1", "1", "--approved")
        self.ok("done", "s1", "grade")
        git("merge", "-q", "--squash", "claude/s1", cwd=self.root)
        git("commit", "-q", "-m", "Squashed PR", cwd=self.root)
        with open(os.path.join(self.root, "later.txt"), "w") as f:
            f.write("later\n")
        git("add", "later.txt", cwd=self.root)
        git("commit", "-q", "-m", "Later work on main", cwd=self.root)
        out = self.ok("cleanup", "s1", "--branches")
        self.assertIn("deleted branch claude/s1", out)
        branches = git("branch", "--list", "claude/*", "--format=%(refname:short)", cwd=self.root).split()
        self.assertEqual(branches, [])


class DiagramTest(RunRepo):
    """Plan and proof diagrams: graph files in the run's data folder, and a mismatch stops the merge."""

    def setUp(self):
        if not shutil.which("node"):
            self.skipTest("node is not installed: the diagram scripts need Node")
        super().setUp()

    def graph(self, name):
        return os.path.join(FIXTURES, name)

    def plan(self, tid="1"):
        return self.ok("diagram", "s1", "plan", self.graph("current.json"), self.graph("expected.json"),
                       "--ticket", tid)

    def proof(self, after, tid="1"):
        return self.drive("diagram", "s1", "proof", self.graph("current.json"), self.graph(after),
                          "--ticket", tid, "--kind", "call-tree")

    def test_graph_files_are_written_under_the_run_data_folder(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.plan()
        self.assertEqual(self.proof("after-match.json").returncode, 0)
        files = [f for f in os.listdir(self.runs) if f.startswith("s1-1-")]
        self.assertEqual(sorted(f for f in files if not f.endswith(".html")),
                         ["s1-1-plan.json", "s1-1-pr.md", "s1-1-proof.json"])
        self.assertLessEqual(set(f for f in files if f.endswith(".html")), {"s1-1-plan.html", "s1-1-proof.html"})
        self.assertEqual(git("status", "--porcelain", "--untracked-files=all", cwd=self.root), "?? tickets.json")

    def test_each_diagram_due_to_the_developer_names_a_page_to_show(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.started_ticket("1")
        plan_page, proof_page = (os.path.join(self.runs, f"s1-1-{w}.html") for w in ("plan", "proof"))
        out = self.plan() + self.proof("after-mismatch.json").stdout
        for page in (plan_page, proof_page):
            self.assertIn(f"Show the developer: {page}" if os.path.exists(page) else "can't draw the diagram page", out)
        self.ok("diagram", "s1", "plan", self.graph("current.json"), self.graph("after-mismatch.json"), "--ticket", "1")
        r = self.jig("merge", "s1", "1")
        self.assertEqual(r.returncode, 3, r.stderr)
        shown = proof_page if os.path.exists(proof_page) else os.path.join(self.runs, "s1-1-pr.md")
        self.assertIn(shown, r.stderr)

    def test_a_mismatch_stops_the_merge_at_level_2_until_the_proof_matches(self):
        self.write(".claude/workflow-runs/grades.md", "**Current autonomy level: 2.**\n")
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        wt = self.started_ticket("1")
        self.plan()
        before = git("rev-parse", "claude/s1", cwd=self.root)
        self.assertNotEqual(self.jig("merge", "s1", "1").returncode, 0, "no proof yet")
        r = self.proof("after-mismatch.json")
        self.assertEqual(r.returncode, 1)
        self.assertIn("changed edge Start -> Finish: mark removed, now unchanged", r.stdout)
        for args in (("merge", "s1", "1"), ("merge", "s1", "1", "--approved"), ("checks", "s1", "1")):
            r = self.jig(*args)
            self.assertEqual(r.returncode, 1, args)
            self.assertIn("proof diagram doesn't match the plan diagram", r.stderr + r.stdout)
        self.assertEqual(git("rev-parse", "claude/s1", cwd=self.root), before)
        self.assertEqual(self.proof("after-match.json").returncode, 0)
        self.jig_ok("checks", "s1", "1")
        self.jig_ok("merge", "s1", "1")
        self.assertNotEqual(git("rev-parse", "claude/s1", cwd=self.root), before)
        self.assertTrue(os.path.isdir(wt))

    def test_an_unknown_ticket_is_refused_and_nothing_written(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        r = self.drive("diagram", "s1", "plan", self.graph("current.json"), self.graph("expected.json"), "--ticket", "12x")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no ticket 12x in run s1", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.runs, "s1-12x-plan.json")))

    def test_no_proof_yet_says_how_to_fix_it(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.started_ticket("1")
        self.plan()
        r = self.jig("checks", "s1", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("fix the code, or agree a new plan diagram with the developer", r.stderr + r.stdout)

    def test_a_new_plan_rechecks_the_existing_proof(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.started_ticket("1")
        self.plan()
        self.assertEqual(self.proof("after-mismatch.json").returncode, 1)
        out = self.ok("diagram", "s1", "plan", self.graph("current.json"), self.graph("after-mismatch.json"),
                      "--ticket", "1")
        self.assertIn("#1: proof matches plan (call-tree)", out)
        self.assertTrue(os.path.exists(os.path.join(self.runs, "s1-1-pr.md")))
        self.plan()
        self.assertFalse(os.path.exists(os.path.join(self.runs, "s1-1-pr.md")))
        r = self.jig("merge", "s1", "1", "--approved")
        self.assertEqual(r.returncode, 1)
        self.assertIn("proof diagram doesn't match the plan diagram", r.stderr)

    def issues_ticket(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.jig_ok("claim", "s1", "1")
        self.write("src/t1.py", "x = 1\n", base=self.state()["tickets"]["1"]["worktree"], commit=True)
        self.plan()
        self.assertEqual(self.proof("after-mismatch.json").returncode, 1)
        self.jig_ok("report", "s1", "1", self.write("r1.md", "proof differs by a node name\n\nISSUES\n"))

    def replan(self):
        return self.ok("diagram", "s1", "plan", self.graph("current.json"), self.graph("after-mismatch.json"),
                       "--ticket", "1")

    def test_an_issues_report_on_the_diagram_alone_merges_on_a_re_recorded_plan(self):
        self.issues_ticket()
        r = self.jig("merge", "s1", "1", "--approved", "--replanned")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no plan diagram re-recorded since its report", r.stderr)
        self.assertIn("--replanned", self.replan())
        self.assertEqual(self.jig("merge", "s1", "1", "--approved").returncode, 1, "ISSUES needs --replanned")
        self.jig_ok("merge", "s1", "1", "--approved", "--replanned")
        self.assertEqual(self.state()["tickets"]["1"]["status"], "merged")
        with open(os.path.join(self.runs, "s1-decisions.md")) as f:
            self.assertIn("merged ticket 1 on its re-recorded plan diagram", f.read())

    def test_a_report_after_the_new_plan_needs_its_own_pass(self):
        self.issues_ticket()
        self.replan()
        self.jig_ok("report", "s1", "1", self.write("r2.md", "a test still fails\n\nISSUES\n"))
        r = self.jig("merge", "s1", "1", "--approved", "--replanned")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no plan diagram re-recorded since its report", r.stderr)

    def test_a_ticket_without_a_plan_diagram_merges_as_before(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.started_ticket("1")
        self.jig_ok("merge", "s1", "1", "--approved")

    def test_a_match_writes_the_pr_section_from_the_template(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.plan()
        out = self.proof("after-match.json").stdout
        line = "#1: proof matches plan (call-tree)"
        self.assertIn(line, out)
        with open(os.path.join(self.runs, "s1-1-pr.md")) as f:
            pr = f.read()
        self.assertTrue(pr.startswith(line + "\n"), pr)
        details = re.search(r"<details>\n<summary>Diagram</summary>\n\n```mermaid\n(.*?)```\n\n</details>", pr, re.S)
        self.assertIsNotNone(details, pr)
        self.assertIn('n1["Check"]', details.group(1))
        self.assertIn("class n1 added", details.group(1))

    def relabelled_proof(self, kind):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.plan()
        return self.drive("diagram", "s1", "proof", self.graph("current.json"), self.graph("after-relabelled.json"),
                          "--ticket", "1", "--kind", kind)

    def test_a_code_proof_takes_the_plans_labels_for_planned_nodes(self):
        r = self.relabelled_proof("call-tree")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.runs, "s1-1-proof.json")) as f:
            labels = {n["id"]: n["label"] for n in json.load(f)["nodes"]}
        self.assertEqual(labels, {"start": "Start", "check": "Check", "finish": "Finish", "helper": "helper",
                          "legacy": "Legacy"})
        with open(os.path.join(self.runs, "s1-1-pr.md")) as f:
            self.assertIn("Check", f.read())

    def test_a_replan_gives_an_existing_code_proof_the_new_plans_labels(self):
        self.relabelled_proof("call-tree")
        with open(self.graph("expected.json")) as f:
            expected = json.load(f)
        for n in expected["nodes"]:
            if n["id"] == "check":
                n["label"] = "Checked"
        newer = os.path.join(self.root, "newer.json")
        with open(newer, "w") as f:
            json.dump(expected, f)
        self.ok("diagram", "s1", "plan", self.graph("current.json"), newer, "--ticket", "1")
        with open(os.path.join(self.runs, "s1-1-proof.json")) as f:
            labels = {n["id"]: n["label"] for n in json.load(f)["nodes"]}
        self.assertEqual(labels["check"], "Checked")

    def test_a_non_code_proof_keeps_its_own_labels_and_fails_on_them(self):
        r = self.relabelled_proof("status-flow")
        self.assertEqual(r.returncode, 1)
        self.assertIn("changed node Start: label Start, now start()", r.stdout)

    def test_drive_and_compare_agree_on_the_code_kinds(self):
        def kinds(path, pattern):
            with open(os.path.join(CORE, *path)) as f:
                return re.search(pattern, f.read()).group(1)
        js = kinds(("skills", "diagram", "scripts", "compare.mjs"), r"CODE_KINDS = \[(.*?)\]")
        py = kinds(("skills", "implement-spec", "scripts", "diagram_step.py"), r"CODE_KINDS = \((.*?)\)")
        self.assertEqual(re.findall(r'"([\w-]+)"', js), re.findall(r'"([\w-]+)"', py))


class CertifyTest(RunRepo):
    """The checks step certifies only the trees that passed, for git-guard's push check."""

    CHECKS_PY = os.path.join(CORE, "skills", "setup-workflow", "scripts", "checks.py")

    def use_checks(self, checks, ignore=""):
        self.write(".claude/workflow.json", json.dumps(dict(SETTINGS, checks=checks)))
        if ignore:
            self.write(".gitignore", f".claude/workflow-runs/\nsetup-ran\n{ignore}\n")
        git("add", "-A", cwd=self.root)
        git("commit", "-q", "-m", "checks", cwd=self.root)
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        return self.started_ticket("1")

    def push(self, wt):
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git push origin HEAD"}, "cwd": wt})
        argv, env = jig_binary.guard(os.path.join(CORE, "hooks"), "git-guard.py", ENV)
        out = subprocess.run(argv, input=payload, capture_output=True, text=True, env=env).stdout.strip()
        return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else None

    def status(self, wt):
        return git("status", "--porcelain", "--untracked-files=all", cwd=wt)

    def test_a_ticket_whose_checks_need_an_untracked_file_is_not_certified(self):
        wt = self.use_checks("test ! -e broken && { test ! -e src/t1.py || test -e needed; }")
        self.write("needed", "local\n", base=wt)
        r = self.jig("checks", "s1", "1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("worktreeSetup", r.stdout, "a missing setup step is named as a possible cause")
        self.assertEqual(self.push(wt), "deny")
        self.assertEqual(self.status(wt), "?? needed", "user files and the index are left untouched")

    def test_a_ticket_with_an_unrelated_untracked_file_is_certified(self):
        wt = self.use_checks("test ! -e broken && test -e .gitignore")
        self.write("notes.md", "local\n", base=wt)
        self.jig_ok("checks", "s1", "1")
        self.assertIsNone(self.push(wt))
        self.assertEqual(self.status(wt), "?? notes.md", "user files and the index are left untouched")

    def test_a_failure_after_a_pass_on_the_same_tree_withdraws_the_pass(self):
        wt = self.use_checks("test ! -e broken && test ! -e flag", ignore="flag")
        self.jig_ok("checks", "s1", "1")
        self.assertIsNone(self.push(wt))
        self.write("flag", "x\n", base=wt)
        failed = subprocess.run([sys.executable, self.CHECKS_PY, wt], capture_output=True, text=True, env=ENV)
        self.assertEqual(failed.returncode, 1, failed.stdout + failed.stderr)
        self.assertEqual(self.push(wt), "deny", "stale evidence no longer authorizes the tree")
        r = self.jig("checks", "s1", "1")
        self.assertNotIn("already passed", r.stdout, "a tree that failed since is checked again, not skipped")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.push(wt), "deny")

    def test_a_failing_worktree_setup_in_the_tracked_checkout_is_logged_and_not_marked_failed(self):
        setup = 'case "$PWD" in *workflow-checks-*) echo SETUP-BROKE; exit 3;; esac'
        self.write(".claude/workflow.json", json.dumps(dict(SETTINGS, worktreeSetup=setup)), commit=True)
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        wt = self.started_ticket("1")
        self.write("notes.md", "local\n", base=wt)
        r = self.jig("checks", "s1", "1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("worktreeSetup failed", r.stdout)
        self.assertNotIn("left out of the commit", r.stdout)
        with open(os.path.join(self.runs, "s1-checks-1.log")) as f:
            self.assertIn("SETUP-BROKE", f.read())
        failed = os.path.join(git("rev-parse", "--absolute-git-dir", cwd=wt), "workflow-checks-failed")
        tree = git("rev-parse", "HEAD^{tree}", cwd=wt)
        self.assertNotIn(tree, open(failed).read() if os.path.exists(failed) else "")
        self.assertIsNotNone(self.push(wt), "HEAD's tree never passed, so the push isn't allowed outright")

    def test_a_tree_that_failed_in_the_run_is_not_skipped_once_trimmed_from_the_failed_list(self):
        wt = self.use_checks("test ! -e broken && test ! -e flag", ignore="flag")
        self.jig_ok("checks", "s1", "1")
        tree = git("rev-parse", "HEAD^{tree}", cwd=wt)
        self.write("flag", "x\n", base=wt)
        subprocess.run([sys.executable, self.CHECKS_PY, wt], capture_output=True, env=ENV)
        self.assertEqual(self.jig("checks", "s1", "1").returncode, 1)
        self.assertNotIn(tree, self.state()["passedTrees"])
        os.remove(git("rev-parse", "--path-format=absolute", "--git-path", "workflow-checks-failed", cwd=wt))
        r = self.jig("checks", "s1", "1")
        self.assertNotIn("already passed", r.stdout)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.push(wt), "deny")


class BootstrapTest(RunRepo):
    """A new repository whose first ticket creates the check command: `start --bootstrap <ticket>`."""

    SCAFFOLD = [{"id": "1", "title": "Scaffold", "touches": ["check"]},
                {"id": "2", "title": "Model", "blockedBy": ["1"], "touches": ["src/model"]},
                {"id": "3", "title": "Page", "blockedBy": ["2"], "touches": ["src/page"]}]

    def setUp(self):
        super().setUp()
        self.write(".claude/workflow.json", json.dumps(dict(SETTINGS, checks="./check")))
        git("add", ".", cwd=self.root)
        git("commit", "-q", "--amend", "-m", "init", cwd=self.root)
        self.scaffold = self.write("scaffold.json", json.dumps(self.SCAFFOLD))
        self.integ = os.path.join(self.worktrees, "s1-integration")

    def decisions(self):
        with open(os.path.join(self.runs, "s1-decisions.md")) as f:
            return f.read()

    def test_a_new_base_failing_its_checks_names_bootstrap_and_the_unblocked_ticket(self):
        r = self.drive("start", "s1", "--tickets", self.scaffold, "--base", "main")
        self.assertEqual(r.returncode, 1)
        self.assertIn("--bootstrap 1", r.stderr)
        self.assertIn("confirm", r.stderr)

    def test_bootstrap_skips_the_base_check_and_setup_until_its_ticket_merges(self):
        out = self.ok("start", "s1", "--tickets", self.scaffold, "--base", "main", "--bootstrap", "1")
        self.assertIn("bootstrap", out)
        self.assertIn("skipped the base checks once", self.decisions())
        self.assertIn("3 now blocked by bootstrap ticket 1", self.decisions())
        self.assertEqual(self.state()["tickets"]["3"]["blockedBy"], ["2", "1"])
        self.assertEqual(re.findall(r"^start (\d+)", self.jig_ok("next", "s1"), re.M), ["1"])
        self.assertFalse(os.path.exists(os.path.join(self.integ, "setup-ran")))
        self.jig_ok("claim", "s1", "1")
        wt = self.state()["tickets"]["1"]["worktree"]
        self.assertFalse(os.path.exists(os.path.join(wt, "setup-ran")))
        self.assertEqual(self.jig("checks", "s1", "1").returncode, 1)
        check = self.write("check", "#!/bin/sh\ntest -e setup-ran\n", base=wt)
        os.chmod(check, 0o755)
        git("add", "check", cwd=wt)
        git("commit", "-q", "-m", "check", cwd=wt)
        self.write("setup-ran", "by hand\n", base=wt)
        self.jig_ok("checks", "s1", "1")
        self.jig_ok("report", "s1", "1", self.write("r.md", "PASS\n"))
        self.jig_ok("merge", "s1", "1", "--approved")
        with open(os.path.join(self.integ, "setup-ran")) as f:
            self.assertEqual(f.read().strip(), self.root)
        self.jig_ok("claim", "s1", "2")
        self.assertTrue(os.path.exists(os.path.join(self.state()["tickets"]["2"]["worktree"], "setup-ran")))

    def test_the_bootstrap_tickets_tracked_tree_is_checked_without_worktree_setup(self):
        self.write(".claude/workflow.json", json.dumps(dict(SETTINGS, checks="./check", worktreeSetup="exit 3")),
                   commit=True)
        self.ok("start", "s1", "--tickets", self.scaffold, "--base", "main", "--bootstrap", "1")
        self.jig_ok("claim", "s1", "1")
        wt = self.state()["tickets"]["1"]["worktree"]
        check = self.write("check", "#!/bin/sh\ntrue\n", base=wt)
        os.chmod(check, 0o755)
        git("add", "check", cwd=wt)
        git("commit", "-q", "-m", "check", cwd=wt)
        self.write("notes.md", "local\n", base=wt)
        self.jig_ok("checks", "s1", "1")

    def test_bootstrap_is_refused_when_the_base_already_passes(self):
        self.write(".claude/workflow.json", json.dumps(SETTINGS), commit=True)
        r = self.drive("start", "s1", "--tickets", self.scaffold, "--base", "main", "--bootstrap", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("already passes its checks", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.runs, "s1-state.json")))
        self.ok("start", "s1", "--tickets", self.scaffold, "--base", "main")
        self.assertTrue(os.path.exists(os.path.join(self.integ, "setup-ran")))

    def test_bootstrap_must_name_a_ticket_with_no_blockers(self):
        for tid in ("9", "2"):
            r = self.drive("start", "s1", "--tickets", self.scaffold, "--base", "main", "--bootstrap", tid)
            self.assertEqual(r.returncode, 1, tid)
            self.assertFalse(os.path.isdir(self.integ), tid)


class PrBodyTemplateTest(unittest.TestCase):
    """The PR body template holds the result line and the merged diagram in a collapsed section."""

    def test_template_has_the_result_line_and_a_collapsed_mermaid_block(self):
        with open(os.path.join(CORE, "skills", "implement-spec", "references", "pr-body.md")) as f:
            template = f.read()
        self.assertRegex(template, r"\{result\}\n\n<details>\n<summary>[^<]+</summary>\n\n\{mermaid\}\n\n</details>")


class SkillStepsTest(unittest.TestCase):
    def test_step_8_keeps_the_timing_page_out_of_the_repository(self):
        with open(os.path.join(CORE, "skills", "implement-spec", "SKILL.md"), encoding="utf-8") as f:
            step = f.read().split("\n8. ")[1].split("\n9. ")[0]
        kept_out = step.split("which never go in the repository")[0]
        self.assertIn("`-timing.html`", kept_out)


if __name__ == "__main__":
    unittest.main()
