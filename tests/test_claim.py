"""Tests for `jig claim`: which tickets it starts, who it says joined the run, and one lock with drive.py.

Every run here is in a temporary repository. test_claim_recovery.py covers interrupted claims.
"""
import fcntl
import json
import os
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_drive  # noqa: E402
import test_schedule  # noqa: E402
import jig_binary  # noqa: E402

BINARY, setUpModule = jig_binary.BINARY, jig_binary.setUpModule
git = test_drive.git
TWO = [{"id": "1", "title": "a", "touches": ["a"]}, {"id": "2", "title": "b", "touches": ["b"]}]
LIMIT = "ticket {} can't start yet: implementer limit reached\n"


class ClaimRepo(test_drive.RunRepo):
    def start(self, tickets=TWO, run="s1", **settings):
        self.write(".claude/workflow.json", json.dumps(dict(test_drive.SETTINGS, **settings)))
        if git("status", "--porcelain", "--untracked-files=no", cwd=self.root):
            git("commit", "-qam", "settings", cwd=self.root)
        self.ok("start", run, "--tickets", self.write(f".claude/workflow-runs/{run}.json", json.dumps(tickets)),
                "--base", "main")

    def popen(self, *args, env=None):
        call = subprocess.Popen(args, cwd=self.root, env=env or self.env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(call.kill)
        return call

    def claiming(self, tid, run="s1", env=None):
        return self.popen(BINARY, "claim", run, tid, env=env)

    def claim(self, tid, run="s1", env=None):
        call = self.claiming(tid, run, env)
        out, err = call.communicate(timeout=60)
        return subprocess.CompletedProcess(call.args, call.returncode, out, err)

    def claimed(self, tid, run="s1"):
        r = self.claim(tid, run)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return r.stdout

    def refused(self, tid, run="s1"):
        r = self.claim(tid, run)
        self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)
        return r.stderr

    def ticket(self, tid="1"):
        return self.state()["tickets"][tid]

    def path(self, tid="1"):
        return os.path.join(self.worktrees, f"s1-{tid}")

    def tip(self, ref="claude/s1", cwd=None):
        return git("rev-parse", ref, cwd=cwd or self.root)

    def edit_state(self, change):
        path = os.path.join(self.runs, "s1-state.json")
        with open(path) as f:
            state = json.load(f)
        change(state)
        with open(path, "w") as f:
            json.dump(state, f)

    def hold_lock(self, run="s1"):
        lock = open(os.path.join(self.runs, f"{run}-state.lock"), "a")
        self.addCleanup(lock.close)
        fcntl.flock(lock, fcntl.LOCK_EX)
        return lock

    def wait_for(self, name):
        deadline = time.monotonic() + 20
        while not os.path.exists(os.path.join(self.root, name)):
            self.assertLess(time.monotonic(), deadline, f"{name} never appeared")
            time.sleep(0.01)

    def still_waiting(self, call):
        with self.assertRaises(subprocess.TimeoutExpired):
            call.wait(timeout=0.7)


class Choices(ClaimRepo):
    def test_every_scheduler_case_is_claimed_or_refused(self):
        self.start()
        with open(test_schedule.CASES) as f:
            cases = json.load(f)
        blank = {"title": "T", "agents": [], "fixes": 0, "branch": None, "worktree": None, "baseCommit": None}
        base = self.state()
        for n, case in enumerate(cases):
            self.write(".claude/workflow.json",
                       json.dumps(dict(test_drive.SETTINGS, implementers=case["implementers"], worktreeSetup="")))
            for tid in case["tickets"]:
                with self.subTest(case["name"], ticket=tid):
                    run = f"c{n}-{tid}"
                    git("branch", f"int-{run}", cwd=self.root)
                    tickets = {t: dict(blank, **v) for t, v in case["tickets"].items()}
                    self.write(f".claude/workflow-runs/runs/{run}-state.json",
                               json.dumps(dict(base, branch=f"int-{run}", tickets=tickets)))
                    why = test_schedule.refusal(tid, case["refused"].get(tid))
                    r = self.claim(tid, run)
                    self.assertEqual((r.returncode, r.stderr), (1, why + "\n") if why else (0, ""))

    def test_a_claim_prints_where_the_ticket_is_and_sets_it_up(self):
        self.start()
        out = self.claimed("2")
        tip = self.tip()
        self.assertEqual(out, f"2: worktree {self.path('2')} on claude/s1-2 at {tip[:7]}. Start its implementer "
                              f"there, then `drive.py started s1 2 --agent <id>`\n")
        self.assertEqual(self.tip("HEAD", self.path("2")), tip)
        with open(os.path.join(self.path("2"), "setup-ran")) as f:
            self.assertEqual(f.read().strip(), self.root)
        self.ok("started", "s1", "2", "--agent", "a1")
        self.assertIn("running: 2", self.ok("next", "s1"))

    def test_the_bootstrap_ticket_gets_its_worktree_without_the_setup(self):
        self.start()
        self.edit_state(lambda s: s.update(bootstrap="1"))
        self.claimed("1")
        self.claimed("2")
        self.assertEqual([os.path.exists(os.path.join(self.path(t), "setup-ran")) for t in "12"], [False, True])

    def test_what_git_says_on_the_side_stays_out_of_the_commit(self):
        self.start()
        r = self.claim("1", env=dict(test_drive.ENV, GIT_TRACE="1"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.ticket()["baseCommit"], self.tip())

    def test_an_id_with_a_slash_names_one_folder(self):
        self.start([{"id": "docs/x", "title": "a", "touches": ["a"]}])
        self.claimed("docs/x")
        self.assertEqual(self.ticket("docs/x")["worktree"], self.path("docs-x"))

    def test_a_wrong_call_changes_nothing(self):
        self.start()
        before = self.state()
        self.assertEqual(self.refused("9"), "no ticket 9 in run s1\n")
        self.assertIn("no run nosuch in", self.refused("1", run="nosuch"))
        self.assertIn("is not a run name", self.refused("1", run="../s1"))
        self.assertFalse(os.path.exists(os.path.join(self.runs, "nosuch-state.lock")))
        r = self.popen(BINARY, "claim", "s1")
        self.assertEqual((r.communicate()[1], r.returncode), ("usage: jig claim <run> <ticket>\n", 2))
        self.assertEqual(self.state(), before)

    def test_a_missing_integration_branch_leaves_no_claim(self):
        self.start()
        self.edit_state(lambda s: s.update(branch="gone"))
        self.assertIn("gone", self.refused("1"))
        self.assertNotIn("claim", self.ticket())


class Joining(ClaimRepo):
    def setUp(self):
        super().setUp()
        self.env.update(CLAUDE_HOME=os.path.join(self.tmp.name, "claude home"), CLAUDE_CODE_SESSION_ID="claimer")
        self.marker = os.path.join(self.env["CLAUDE_HOME"], "run-sessions", "claimer.json")

    def marked(self):
        with open(self.marker) as f:
            return json.load(f)

    def agents(self):
        with open(os.path.join(self.runs, "s1-agents.md")) as f:
            return f.read()

    def test_the_agents_file_is_the_one_drive_writes_from_the_same_state(self):
        self.start()
        self.claimed("1")
        self.ok("started", "s1", "1", "--agent", "a1")
        self.ok("started", "s1", "1", "--agent", "a2")
        self.ok("started", "s1", "--work", "Review fixes", "--agent", "a3")
        self.claimed("2")
        by_jig = self.agents()
        self.assertIn("| 1 a | claude/s1-1 | a1, a2 |", by_jig)
        os.remove(os.path.join(self.runs, "s1-agents.md"))
        self.ok("done", "s1", "explore")
        self.assertEqual(self.agents(), by_jig)

    def test_without_a_session_nothing_is_marked_and_the_agents_file_says_so(self):
        del self.env["CLAUDE_CODE_SESSION_ID"]
        self.start()
        self.claimed("1")
        self.assertFalse(os.path.exists(self.marker))
        self.assertIn("Orchestrating sessions: not recorded.", self.agents())

    def test_a_session_joins_once_and_its_marker_keeps_what_else_it_holds(self):
        self.start()
        with open(self.marker, "w") as f:
            json.dump({"adhoc": True, "run": "another"}, f)
        self.claimed("1")
        self.claimed("2")
        self.assertEqual(self.state()["sessions"], ["claimer"])
        self.assertEqual(self.marked(), {"adhoc": True, "run": os.path.join(self.runs, "s1-state.json")})

    def test_a_damaged_marker_is_replaced(self):
        self.start()
        for text in ("{", "[]", ""):
            with self.subTest(text):
                with open(self.marker, "w") as f:
                    f.write(text)
                self.refused("9")
                self.assertEqual(self.marked(), {"run": os.path.join(self.runs, "s1-state.json")})

    def test_a_refused_claim_still_joins_the_session_as_the_driver_did(self):
        self.start(implementers=0)
        os.remove(self.marker)
        self.refused("1")
        self.assertEqual(self.marked(), {"run": os.path.join(self.runs, "s1-state.json")})

    def test_jigs_own_session_id_comes_first_and_a_bad_one_stops_the_claim(self):
        self.start()
        self.env["JIG_SESSION_ID"] = "../up"
        self.assertIn("JIG_SESSION_ID is '../up', not a session id", self.refused("1"))
        self.assertEqual(self.ticket()["status"], "pending")
        self.env["JIG_SESSION_ID"] = "neutral"
        self.claimed("1")
        self.assertEqual(self.state()["sessions"], ["claimer", "neutral"])


class Together(ClaimRepo):
    def race(self, *calls):
        ends = [call.communicate(timeout=60)[1] for call in calls]
        self.assertEqual(sorted(call.returncode for call in calls), [0, 1], ends)
        lost = next(i for i, call in enumerate(calls) if call.returncode)
        self.assertEqual(ends[lost], LIMIT.format(lost + 1))
        self.assertEqual(self.ticket(str(2 - lost))["status"], "running")
        self.assertEqual(self.ticket(str(lost + 1))["status"], "pending")
        branches = git("branch", "--list", "claude/s1-*", "--format=%(refname:short)", cwd=self.root)
        self.assertEqual(branches, f"claude/s1-{2 - lost}")

    def test_two_claims_at_once_cannot_share_the_last_slot(self):
        self.start(implementers=1, worktreeSetup="sleep 1")
        self.race(self.claiming("1"), self.claiming("2"))

    def test_a_claim_and_drive_worktree_at_once_cannot_share_the_last_slot(self):
        self.start(implementers=1, worktreeSetup="sleep 1")
        self.race(self.claiming("1"),
                  self.popen(sys.executable, test_drive.DRIVE, "worktree", "s1", "2", "--repo", self.root))

    def test_a_note_written_during_a_claim_is_kept_with_it(self):
        self.start(worktreeSetup='touch "$MAIN/ready"; [ "${PWD##*-}" = integration ] || '
                                 '{ n=0; until [ -e "$MAIN/release" ] || [ $((n += 1)) -gt 600 ]; '
                                 'do sleep 0.05; done; }')
        os.remove(os.path.join(self.root, "ready"))
        claim = self.claiming("1")
        self.wait_for("ready")
        note = self.popen(sys.executable, test_drive.DRIVE, "note", "s1", "open", "kept", "--repo", self.root)
        try:
            self.still_waiting(note)
        finally:
            self.write("release", "")
        for call in (claim, note):
            _, err = call.communicate(timeout=30)
            self.assertEqual(call.returncode, 0, err)
        self.assertEqual(self.ticket()["status"], "running")
        self.assertEqual(self.state()["notes"], [{"kind": "open", "text": "kept"}])

    def test_a_claim_waits_for_a_python_writer_and_keeps_what_it_wrote(self):
        self.start()
        lock = self.hold_lock()
        claim = self.claiming("1")
        self.still_waiting(claim)
        self.edit_state(lambda s: s["notes"].append({"kind": "open", "text": "first"}))
        lock.close()
        _, err = claim.communicate(timeout=30)
        self.assertEqual(claim.returncode, 0, err)
        self.assertEqual(self.state()["notes"], [{"kind": "open", "text": "first"}])

    def test_a_claim_in_one_run_does_not_wait_for_another_run(self):
        self.start()
        self.start(run="s2")
        self.hold_lock("s1")
        self.assertIn("2: worktree", self.claimed("2", run="s2"))


if __name__ == "__main__":
    unittest.main()
