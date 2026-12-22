"""Tests for ticket scheduling: the rules in schedule.py, and the driver commands that use them."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_drive  # noqa: E402

SKILL = os.path.join(test_drive.CORE, "skills", "implement-spec")
sys.path.insert(0, os.path.join(SKILL, "scripts"))
import schedule  # noqa: E402

CASES = os.path.join(test_drive.CORE, "tests", "fixtures", "schedule", "cases.json")
ALL_STATES = [
    {"id": "10", "title": "Ten", "touches": ["ten"]},
    {"id": "9", "title": "Nine", "touches": ["nine"]},
    {"id": "1", "title": "Running", "touches": ["one"]},
    {"id": "2", "title": "Issues", "touches": ["two"]},
    {"id": "3", "title": "Pass", "touches": ["three"]},
    {"id": "4", "title": "Conflict", "touches": ["four"]},
    {"id": "5", "title": "Blocked", "touches": ["five"]},
    {"id": "6", "title": "Behind", "blockedBy": ["5"], "touches": ["six"]},
    {"id": "7", "title": "Overlaps", "touches": ["three/x"]},
]
STATUSES = {"1": "running", "2": "issues", "3": "pass", "4": "conflict", "5": "blocked"}
NEXT = """\
start 10: Ten  (`drive.py worktree s1 10`)
blocked by a blocked ticket: 6
running: 1
fix agent needed: 2 (1 of 2 fixes used), worktree /w/2
ready to merge: 3  (`drive.py merge s1 3`)
merger needed: 4 conflicts with the integration branch; resolve it in /w/4 by merging claude/s1 into b4, then merge again
"""
LIMIT = "ticket {} can't start yet: implementer limit reached\n"
HELD = "ticket {} can't start yet: a blocker isn't merged or its areas overlap a running ticket\n"
REFUSALS = {"limit": LIMIT.strip(), "held": HELD.strip()}


def ticket(status, *blockers):
    return {"status": status, "blockedBy": list(blockers), "touches": ["a"]}


class ScheduleTest(unittest.TestCase):
    def test_every_case_starts_and_refuses_the_same_tickets(self):
        with open(CASES) as f:
            cases = json.load(f)
        for case in cases:
            tickets, implementers = case["tickets"], case["implementers"]
            with self.subTest(case["name"]):
                self.assertEqual(schedule.to_start(tickets, implementers), case["start"])
                self.assertEqual(sorted(schedule.stuck(tickets)), case["stuck"])
                refused = {tid: schedule.refusal(tickets, tid, implementers) for tid in tickets}
                self.assertEqual({tid: why for tid, why in refused.items() if why},
                                 {tid: REFUSALS.get(why, f"ticket {{}} is {why}, not pending").format(tid)
                                  for tid, why in case["refused"].items()})

    def test_stage_a_is_over_once_the_rest_is_merged_blocked_or_stuck(self):
        over = {"1": ticket("merged"), "2": ticket("blocked"), "3": ticket("pending", "2")}
        self.assertTrue(schedule.stage_a_over(over))
        for status in ("pending", "running", "issues", "pass", "conflict"):
            self.assertFalse(schedule.stage_a_over(dict(over, **{"4": ticket(status)})), status)


class ScheduleCliTest(test_drive.RunRepo):
    def start(self, tickets, **settings):
        self.write(".claude/workflow.json", json.dumps(dict(test_drive.SETTINGS, **settings)), commit=True)
        self.ok("start", "s1", "--tickets", self.write("t.json", json.dumps(tickets)), "--base", "main")

    def start_in_every_state(self, implementers):
        self.start(ALL_STATES, implementers=implementers)
        state = self.state()
        for tid, status in STATUSES.items():
            state["tickets"][tid].update(status=status, fixes=1, worktree=f"/w/{tid}", branch=f"b{tid}")
        with open(os.path.join(self.runs, "s1-state.json"), "w") as f:
            json.dump(state, f)

    def refused(self, tid):
        r = self.drive("worktree", "s1", tid)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        return r.stderr

    def test_next_prints_every_ticket_state_exactly(self):
        self.start_in_every_state(implementers=4)
        self.assertEqual(self.ok("next", "s1"), NEXT)

    def test_worktree_starts_a_ticket_next_did_not_name_and_refuses_the_rest_exactly(self):
        self.start_in_every_state(implementers=4)
        self.assertEqual(self.refused("1"), "ticket 1 is running, not pending\n")
        self.assertEqual(self.refused("6"), HELD.format(6))
        self.assertEqual(self.refused("7"), HELD.format(7))
        out = self.ok("worktree", "s1", "9")
        wt = self.state()["tickets"]["9"]["worktree"]
        tip = test_drive.git("rev-parse", "--short=7", "claude/s1", cwd=self.root)
        self.assertEqual(out, f"9: worktree {wt} on claude/s1-9 at {tip}. Start its implementer there, then "
                              f"`drive.py started s1 9 --agent <id>`\n")
        self.assertEqual(self.refused("10"), LIMIT.format(10))

    def test_two_worktree_calls_at_once_cannot_share_the_last_slot(self):
        self.start([{"id": "1", "title": "a", "touches": ["a"]}, {"id": "2", "title": "b", "touches": ["b"]}],
                   implementers=1, worktreeSetup="sleep 1")
        calls = [subprocess.Popen([sys.executable, test_drive.DRIVE, "worktree", "s1", tid, "--repo", self.root],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=test_drive.ENV)
                 for tid in ("1", "2")]
        errors = [call.communicate(timeout=60)[1] for call in calls]
        self.assertEqual(sorted(call.returncode for call in calls), [0, 1], errors)
        lost = next(i for i, call in enumerate(calls) if call.returncode)
        self.assertEqual(errors[lost], LIMIT.format(lost + 1))
        self.assertEqual(sorted(t["status"] for t in self.state()["tickets"].values()), ["pending", "running"])
        branches = test_drive.git("branch", "--list", "claude/s1-*", "--format=%(refname:short)", cwd=self.root)
        self.assertEqual(branches, f"claude/s1-{2 - lost}")

    def test_an_installed_skill_schedules_the_same_from_another_folder(self):
        self.start_in_every_state(implementers=4)
        with tempfile.TemporaryDirectory() as elsewhere:
            os.makedirs(os.path.join(elsewhere, "skills"))
            os.symlink(SKILL, os.path.join(elsewhere, "skills", "implement-spec"))
            drive = os.path.join(elsewhere, "skills", "implement-spec", "scripts", "drive.py")

            def run(*args):
                return subprocess.run([sys.executable, drive, *args, "--repo", self.root], cwd=elsewhere,
                                      capture_output=True, text=True, env=test_drive.ENV)
            shown = run("next", "s1")
            self.assertEqual((shown.stdout, shown.stderr), (NEXT, ""))
            self.assertEqual(run("worktree", "s1", "7").stderr, HELD.format(7))
            self.assertEqual(run("worktree", "s1", "10").returncode, 0)
        self.assertEqual(self.state()["tickets"]["10"]["status"], "running")


if __name__ == "__main__":
    unittest.main()
