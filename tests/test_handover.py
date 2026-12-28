"""Tests for the installed skills handing claims, scheduling, status and briefs over to `jig`, and stopping without it.

Each test runs the scripts through the links install.sh makes, in a home of their own, with nothing pointing them
at `jig` but the default folder.
"""
import json
import os
import re
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_claim_recovery  # noqa: E402
import test_bench  # noqa: E402
import test_drive  # noqa: E402
import test_schedule  # noqa: E402
import test_switch  # noqa: E402

setUpModule, git, bench = jig_binary.setUpModule, test_drive.git, test_bench.bench
TOO_OLD = "#!/bin/sh\necho 'usage: jig <command>\n\n  jig status <run> [--json]\n      Shows a run.' >&2\nexit 2\n"

MEETS_4 = ('#!/bin/sh\nif [ "$2" -le 4 ]; then echo old; exit 0; fi\n'
           "echo 'usage: jig <command>' >&2\nexit 2\n")


class Installed(test_switch.Switch):
    def setUp(self):
        super().setUp()
        self.env["CLAUDECODE"] = "1"
        self.env.pop("CODEX_THREAD_ID", None)

    def script(self, skill, name, *args, **env):
        path = os.path.join(self.skills, skill, "scripts", name)
        return subprocess.run([sys.executable, path, *args], cwd=self.root, env=dict(self.env, **env),
                              stdin=subprocess.DEVNULL, capture_output=True, text=True)

    def drive(self, *args):
        return self.script("implement-spec", "drive.py", *jig_binary.with_facts(args))

    def stage(self, *args):
        return self.script("implement", "stage.py", *args, "--session", "s")

    def save(self, name, state):
        self.write(f"data/runs/{name}-state.json", json.dumps(state))


class Scheduling(Installed):
    def test_every_scheduler_case_starts_and_refuses_the_same_tickets(self):
        self.start()
        with open(test_schedule.CASES) as f:
            cases = json.load(f)
        blank = {"title": "T", "agents": [], "fixes": 0, "branch": None, "worktree": None, "baseCommit": None}
        base = self.state()
        for n, case in enumerate(cases):
            self.write(".claude/workflow.json", json.dumps(dict(
                test_drive.SETTINGS, runData="data", implementers=case["implementers"], worktreeSetup="")))
            tickets = {tid: dict(blank, **t) for tid, t in case["tickets"].items()}
            self.save(f"c{n}", dict(base, tickets=tickets))
            printed = self.jig_ok("next", f"c{n}")
            with self.subTest(case["name"]):
                self.assertEqual(re.findall(r"^start (\S+):", printed, re.M), case["start"])
                self.assertEqual(re.findall(r"^blocked by a blocked ticket: (\S+)", printed, re.M), case["stuck"])
            for tid in tickets:
                with self.subTest(case["name"], ticket=tid):
                    run = f"c{n}-{tid}"
                    git("branch", f"int-{run}", cwd=self.root)
                    self.save(run, dict(base, branch=f"int-{run}", tickets=tickets))
                    r = self.jig("claim", run, tid)
                    why = test_schedule.refusal(tid, case["refused"].get(tid))
                    self.assertEqual((r.returncode, r.stderr), (1, why + "\n") if why else (0, ""))

    def test_status_and_next_print_what_the_python_driver_printed(self):
        bench.setup_repo(self.root)
        self.values["runs"] = os.path.join(self.root, ".claude", "workflow-runs", "runs")
        for name in sorted(os.listdir(os.path.join(test_switch.FIXTURES, "printed"))):
            with self.subTest(name):
                command, run = name.removesuffix(".txt").split("-")
                flags = ["--spec"] if command == "status" else []
                based = "0" * 40
                new = f"Settings used: not recorded\nStart commit: {based}\nEnd commit: not recorded\n" if flags else ""
                self.assertEqual(self.jig_ok(command, run, *flags), self.recorded(f"printed/{name}") + new)

    def test_next_names_the_step_that_is_really_next(self):
        bench.setup_repo(self.root)
        self.assertIn("at e2e (step 7: the full end-to-end suite on the integration branch)",
                      self.jig_ok("next", "benchreviewed"))
        self.assertIn("for run benchreviewed at e2e", self.jig_ok("brief", "benchreviewed"))

    def test_a_blocked_report_names_the_tickets_behind_it(self):
        self.start()
        self.jig_ok("claim", "s1", "1")
        out = self.jig_ok("report", "s1", "1", self.write("r.md", "BLOCKED\n"))
        self.assertIn("Also stuck behind it: 4", out)

    def test_a_ticket_run_of_the_same_name_does_not_get_in_the_drivers_way(self):
        self.start(run="7")
        self.write("data/runs/7-implement.json", json.dumps({"phase": "build", "sessions": []}))
        self.assertIn("claude/7", self.jig_ok("status", "7", "--spec"))
        self.assertIn("run 7 at tickets", self.jig_ok("brief", "7"))
        self.jig_ok("claim", "7", "1")
        self.assertIn("Also stuck behind it: 4", self.jig_ok("report", "7", "1", self.write("r.md", "BLOCKED\n")))


class Joining(Installed):
    def test_join_signs_a_later_session_into_the_run(self):
        self.as_session("first")
        self.start()
        r = self.drive("join", "s1", "--session", "later")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.state()["sessions"], ["first", "later"])
        marker = json.loads(self.saved(self.home, ".claude", "run-sessions", "later.json"))
        self.assertEqual(marker["run"], os.path.join(self.runs, "s1-state.json"))
        self.assertIn("first, later", self.saved(self.runs, "s1-agents.md"))

    def test_join_without_a_session_id_is_refused(self):
        self.as_session("first")
        self.start()
        del self.env["JIG_SESSION_ID"]
        r = self.drive("join", "s1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("join needs a session id", r.stderr)


class Interrupted(Installed):
    with_git = test_claim_recovery.Recovery.with_git
    def test_drive_worktree_finishes_a_claim_a_crash_interrupted(self):
        for fault, says in ((test_claim_recovery.DIE, ""),
                            (f'"{test_claim_recovery.GIT}" "$@"; {test_claim_recovery.DIE}', "reused the worktree")):
            with self.subTest(says):
                run = f"r{len(says)}"
                self.start(run=run)
                state = os.path.join(self.runs, f"{run}-state.json")
                path = f'{self.with_git(fault)["PATH"]}'
                subprocess.run([self.program, "claim", run, "1"], cwd=self.root, env=dict(self.env, PATH=path), capture_output=True)
                left = json.loads(self.saved(state))["tickets"]["1"]
                self.assertEqual((left["status"], "claim" in left), ("pending", True))
                out = self.jig_ok("claim", run, "1")
                self.assertIn(says, out)
                ticket = json.loads(self.saved(state))["tickets"]["1"]
                self.assertEqual((ticket["status"], "claim" in ticket), ("running", False))
                self.assertTrue(os.path.exists(os.path.join(ticket["worktree"], ".git")))


class WithoutTheProgram(Installed):
    SPEC = (("join", "s1"),)

    def stops(self, call, *args, says):
        r = call(*args)
        self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)
        for text in (says, self.program, os.path.join(jig_binary.CORE, "install.sh"), "cargo build --release"):
            self.assertIn(text, r.stderr)

    def every_command_stops(self, says):
        for args in self.SPEC:
            with self.subTest(args):
                self.stops(self.drive, *args, says=says)
        with self.subTest("start"):
            self.stops(self.drive, "start", "s2", "--tickets", self.tickets, "--base", "main", says=says)
            self.stops(self.stage, "start", "7", says=says)
        self.assertEqual(self.state()["tickets"]["1"]["status"], "pending")
        self.assertEqual([name for name in os.listdir(self.runs) if not name.startswith(("s1", "s2-state.lock"))], [])
        self.assertEqual(git("branch", "--list", "claude/s2", cwd=self.root), "")

    def test_with_none_installed_the_skills_stop_and_say_how_to_install_it(self):
        self.start()
        os.remove(self.program)
        self.every_command_stops("none runs at")

    def test_with_one_that_is_too_old_they_stop_and_say_how_to_replace_it(self):
        self.start()
        with open(self.program, "w") as f:
            f.write(TOO_OLD)
        self.every_command_stops("is too old")

    def test_with_one_that_only_meets_4_they_stop(self):
        self.start()
        with open(self.program, "w") as f:
            f.write(MEETS_4)
        self.every_command_stops("is too old")

    def test_with_one_that_does_not_run_they_stop(self):
        self.start()
        os.chmod(self.program, 0o644)
        self.stops(self.drive, "join", "s1", says="none runs at")

    def test_a_program_that_wants_more_than_it_has_says_what_an_old_one_says(self):
        for needs, code in (("4", 0), ("999", 2), ("x", 2)):
            r = subprocess.run([self.program, "--needs", needs, "--version"], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stderr.startswith("usage: jig <command>")), (code, bool(code)))


if __name__ == "__main__":
    unittest.main()
