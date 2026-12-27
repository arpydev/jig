"""Tests for `jig runs`, and for the recorded facts `jig status` shows."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_status import BINARY, Repo, everything, setUpModule  # noqa: E402, F401

STEPS = ("explore", "tickets", "review", "e2e", "grade", "pr", "cleanup", "retro")


def ticket(**more):
    return dict({"phase": "build", "sessions": ["s1"], "owner": {"host": "claude", "branch": "b", "worktree": "/w"}},
                **more)


def spec(status, done=()):
    return {"branch": "int", "worktree": "/i", "sessions": ["s1"],
            "tickets": {"1": {"title": "A", "status": status, "blockedBy": []}},
            "steps": {step: {"state": "done" if step in done else "pending"} for step in STEPS}}


class Listing(Repo):
    def setUp(self):
        super().setUp()
        for name in os.listdir(self.runs):
            os.remove(os.path.join(self.runs, name))

    def listed(self):
        return {run["run"]: run for run in json.loads(self.ok([BINARY, "runs"]))["runs"]}

    def test_every_run_of_both_kinds_is_listed_and_a_spec_run_never_reads_as_waiting_or_ready(self):
        self.save("1-implement.json", ticket(title="One", startedAt="2026-12-01T10:00:00Z"))
        self.save("2-implement.json", ticket(phase="grill", checkpoint={"phase": "plan", "status": "waiting"}))
        self.save("3-implement.json", ticket(phase="retro", finished="2026-12-02"))
        self.save("active-state.json", spec("running"))
        self.save("over-state.json", spec("merged"))
        self.save("done-state.json", spec("merged", done=STEPS[1:]))
        shown = self.listed()
        self.assertEqual({name: run["state"] for name, run in shown.items()},
                         {"1": "in-session", "2": "waiting", "3": "finished",
                          "active": "in-session", "over": "unknown", "done": "finished"})
        self.assertEqual(shown["1"], {
            "project": "repo", "run": "1", "kind": "ticket", "title": "One", "state": "in-session",
            "phase": "build", "progress": None, "owner": {"host": "claude", "branch": "b", "worktree": "/w"},
            "checkpoint": None, "started": "2026-12-01T10:00:00Z", "finished": None, "problem": None})
        self.assertEqual(shown["over"]["phase"], "tickets")
        self.assertEqual(shown["2"]["checkpoint"], {"phase": "plan"})
        self.assertEqual(shown["3"]["finished"], "2026-12-02")
        self.assertEqual(shown["active"], {
            "project": "repo", "run": "active", "kind": "spec", "title": None, "state": "in-session",
            "phase": "tickets", "progress": {"merged": 0, "tickets": 1},
            "owner": {"host": None, "branch": "int", "worktree": "/i"},
            "checkpoint": None, "started": None, "finished": None, "problem": None})

    def test_the_most_recently_changed_run_comes_first(self):
        for name, changed in (("a", 100), ("b", 300), ("c", 200)):
            self.save(f"{name}-implement.json", ticket())
            os.utime(os.path.join(self.runs, f"{name}-implement.json"), (changed, changed))
        self.assertEqual(list(self.listed()), ["b", "c", "a"])

    def test_a_run_that_cannot_be_read_is_listed_with_why_beside_the_others(self):
        self.save("good-implement.json", ticket())
        with open(os.path.join(self.runs, "cut-state.json"), "w") as f:
            f.write('{"tickets": {')
        self.save("new-implement.json", ticket(version=2))
        self.save("short-implement.json", {"phase": "build"})
        shown = self.listed()
        self.assertEqual(shown["good"]["state"], "in-session")
        for name, why in (("cut", "is not valid JSON"), ("new", "format 2"), ("short", "sessions")):
            with self.subTest(name=name):
                self.assertIn(why, shown[name]["problem"])
                self.assertEqual(shown[name]["state"], "unknown")

    def test_listing_writes_nothing(self):
        self.save("1-implement.json", ticket())
        before = everything(self.root, self.home)
        self.ok([BINARY, "runs"])
        self.assertEqual(everything(self.root, self.home), before)

    def test_a_project_with_no_runs_folder_has_no_runs(self):
        os.rmdir(self.runs)
        self.assertEqual(self.listed(), {})

    def test_it_takes_no_arguments(self):
        self.assertEqual(self.call([BINARY, "runs", "1"]).returncode, 2)


class Facts(Repo):
    def test_status_gives_the_recorded_settings_and_commits_or_says_they_were_not(self):
        told = {"settings": {"model": "x"}, "startCommit": "aaa", "endCommit": "bbb"}
        cases = [
            ("done-implement.json", ticket(finished="2026-12-02", **told),
             ({"model": "x"}, "aaa", "bbb"), ('{"model":"x"}', "aaa", "bbb")),
            ("going-implement.json", ticket(settings={"model": "x"}, startCommit="aaa"),
             ({"model": "x"}, "aaa", "not recorded"), ('{"model":"x"}', "aaa", "not recorded")),
            ("old-state.json", spec("running"), ("not recorded",) * 3, ("not recorded",) * 3)]
        for file, state, facts, lines in cases:
            name = file.split("-")[0]
            with self.subTest(name=name):
                self.save(file, state)
                shown = self.json(name)
                self.assertEqual((shown["settings"], shown["startCommit"], shown["endCommit"]), facts)
                self.assertTrue(self.text(name).endswith(
                    f"\nSettings used: {lines[0]}\nStart commit: {lines[1]}\nEnd commit: {lines[2]}\n"))


if __name__ == "__main__":
    unittest.main()
