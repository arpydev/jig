"""The facts a run records about itself: Jig version, kind, title, times, commits and settings."""
import json
import os
import shlex
import subprocess
import sys
import unittest
from datetime import datetime

import test_drive
from jig_binary import setUpModule  # noqa: F401
from test_stage import SETTINGS, StageBase

KINDS = ("feature", "fix", "refactor", "docs", "chore")


def git(root, *args):
    ran = subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                          *args], capture_output=True, text=True, check=True)
    return ran.stdout.strip()


def commit(root, name):
    with open(os.path.join(root, name), "w") as f:
        f.write(name)
    git(root, "add", name)
    git(root, "commit", "-qm", name)
    return git(root, "rev-parse", "HEAD")


def other_version(env, folder, version):
    """An environment whose `jig` says it is <version> and otherwise is the real one."""
    os.makedirs(folder)
    path = os.path.join(folder, "jig")
    real = shlex.quote(os.path.join(env["JIG_BIN_DIR"], "jig"))
    with open(path, "w") as f:
        f.write(f'#!/bin/sh\ncase "$*" in *--version*) echo "jig {version}";; *) exec {real} "$@";; esac\n')
    os.chmod(path, 0o755)
    return dict(env, JIG_BIN_DIR=folder)


class TicketRun(StageBase):
    def test_a_start_records_the_version_the_start_time_and_the_settings(self):
        self.ok("start", "7")
        state = self.state()
        self.assertEqual(state["jigVersions"], [{"version": "built from source", "phase": "grill"}])
        self.assertIsNotNone(datetime.fromisoformat(state["startedAt"]).tzinfo)
        self.assertEqual(state["settings"], SETTINGS)

    def test_a_later_stage_adds_the_version_only_when_it_differs(self):
        self.begin()
        self.at_build()
        self.ok("start", "7")
        self.assertEqual(len(self.state()["jigVersions"]), 1)
        self.env = other_version(self.env, os.path.join(self.root, "newer"), "9.9.9")
        self.ok("start", "7")
        self.assertEqual(self.state()["jigVersions"][1:], [{"version": "9.9.9", "phase": "build"}])

    def test_each_kind_is_saved_with_the_title(self):
        self.ok("start", "7")
        for kind in KINDS:
            self.ok("about", "7", kind, "Greet by name")
            self.assertEqual((self.state()["taskKind"], self.state()["title"]), (kind, "Greet by name"))

    def test_a_kind_off_the_list_is_refused_with_the_list(self):
        self.ok("start", "7")
        self.assertIn(", ".join(KINDS), self.refused("about", "7", "spike", "Greet by name"))
        self.assertNotIn("taskKind", self.state())

    def test_a_run_saved_before_this_reads_as_not_recorded_and_carries_on(self):
        self.ok("start", "7")
        path = os.path.join(self.runs, "7-implement.json")
        old = {k: v for k, v in self.state().items() if k not in ("startedAt", "settings", "jigVersions")}
        with open(path, "w") as f:
            json.dump(old, f)
        self.ok("start", "7")
        for key in ("startedAt", "settings", "jigVersions", "taskKind", "title"):
            self.assertNotIn(key, self.state())

    def test_the_commits_follow_the_branch_through_a_rebase_and_the_finish_is_timed(self):
        git(self.root, "symbolic-ref", "HEAD", "refs/heads/main")
        first = commit(self.root, "base")
        git(self.root, "switch", "-qc", "work")
        self.ok("start", "7")
        self.assertEqual((self.state()["startCommit"], self.state()["endCommit"]), (first, first))
        commit(self.root, "one")
        git(self.root, "switch", "-q", "main")
        moved = commit(self.root, "elsewhere")
        git(self.root, "switch", "-q", "work")
        git(self.root, "rebase", "-q", "main")
        head = git(self.root, "rev-parse", "HEAD")
        self.ok("start", "7")
        self.assertEqual((self.state()["startCommit"], self.state()["endCommit"]), (moved, head))
        git(self.root, "switch", "-q", "main")
        git(self.root, "merge", "-q", "--ff-only", "work")
        state = self.state()
        state["phase"] = "retro"
        with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
            json.dump(state, f)
        self.ok("finish", "7")
        state = self.state()
        self.assertEqual((state["startCommit"], state["endCommit"]), (moved, head), "a merged branch keeps them")
        self.assertGreaterEqual(datetime.fromisoformat(state["finishedAt"]),
                                datetime.fromisoformat(state["startedAt"]))

    def commits(self):
        return self.state()["startCommit"], self.state()["endCommit"]

    def at_retro(self):
        state = self.state()
        state["phase"] = "retro"
        with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
            json.dump(state, f)

    def on_a_new_branch(self):
        git(self.root, "symbolic-ref", "HEAD", "refs/heads/main")
        base = commit(self.root, "base")
        git(self.root, "switch", "-qc", "work")
        self.ok("start", "7")
        return base

    def merge_and_finish(self):
        git(self.root, "switch", "-q", "main")
        git(self.root, "merge", "-q", "--ff-only", "work")
        self.at_retro()
        self.ok("finish", "7")

    def test_a_branch_merged_before_any_later_stage_keeps_its_start(self):
        base = self.on_a_new_branch()
        head = commit(self.root, "one")
        self.merge_and_finish()
        self.assertEqual(self.commits(), (base, head))

    def test_a_commit_after_the_last_stage_is_the_end_once_merged(self):
        base = self.on_a_new_branch()
        commit(self.root, "one")
        self.ok("start", "7")
        fix = commit(self.root, "fix")
        self.merge_and_finish()
        self.assertEqual(self.commits(), (base, fix))

    def test_a_branch_rebased_and_merged_after_the_last_stage_keeps_its_own_commits(self):
        base = self.on_a_new_branch()
        mine = commit(self.root, "mine")
        self.ok("start", "7")
        git(self.root, "switch", "-q", "main")
        commit(self.root, "others")
        git(self.root, "switch", "-q", "work")
        git(self.root, "rebase", "-q", "main")
        self.merge_and_finish()
        self.assertEqual(self.commits(), (base, mine))

    def test_an_older_run_already_merged_records_no_commits(self):
        git(self.root, "symbolic-ref", "HEAD", "refs/heads/main")
        commit(self.root, "base")
        self.ok("start", "7")
        later = ("startedAt", "startCommit", "endCommit")
        with open(os.path.join(self.runs, "7-implement.json")) as f:
            old = {k: v for k, v in json.load(f).items() if k not in later}
        with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
            json.dump(old, f)
        self.ok("start", "7")
        self.assertNotIn("startCommit", self.state())

    def test_finishing_again_keeps_the_first_finish_time(self):
        self.ok("start", "7")
        self.at_retro()
        self.ok("finish", "7")
        state = self.state()
        state["finishedAt"] = "2026-01-02T03:04:05+00:00"
        with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
            json.dump(state, f)
        self.ok("finish", "7")
        self.assertEqual(self.state()["finishedAt"], "2026-01-02T03:04:05+00:00")

    def test_a_title_is_one_short_line(self):
        self.ok("start", "7")
        for title in ("", "   ", "x" * 201, "a\rb", "a\u2028b"):
            self.refused("about", "7", "fix", title)
        self.assertNotIn("title", self.state())
        self.ok("about", "7", "fix", "x" * 200)

    def test_a_title_with_a_non_breaking_space_or_a_joiner_is_saved_as_given(self):
        self.ok("start", "7")
        title = "Fix\u00a0the \U0001f469\u200d\U0001f4bb and \u0645\u06cc\u200c\u0634\u0648\u062f"
        self.ok("about", "7", "fix", title)
        self.assertEqual(self.state()["title"], title)


class SpecRun(test_drive.RunRepo):
    def test_a_spec_run_records_its_facts_from_start_to_finish(self):
        base = git(self.root, "rev-parse", "main")
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main", "--kind", "feature", "--title", "Models")
        state = self.state()
        self.assertEqual((state["taskKind"], state["title"]), ("feature", "Models"))
        self.assertEqual(state["jigVersions"], [{"version": "built from source", "phase": "explore"}])
        self.assertEqual((state["startCommit"], state["endCommit"]), (base, base))
        self.assertEqual(state["settings"]["version"], 1)
        head = commit(state["worktree"], "work")
        self.ok("done", "s1", "explore")
        self.env = other_version(self.env, os.path.join(self.tmp.name, "newer"), "9.9.9")
        self.ok("join", "s1", "--session", "s2")
        self.assertEqual(self.state()["jigVersions"][1:], [{"version": "9.9.9", "phase": "tickets"}])
        self.assertNotIn("finishedAt", self.state())
        self.ok("done", "s1", "retro")
        state = self.state()
        self.assertEqual((state["startCommit"], state["endCommit"]), (base, head))
        self.assertIn("finishedAt", state)
        state["finishedAt"] = "2026-01-02T03:04:05+00:00"
        with open(os.path.join(self.runs, "s1-state.json"), "w") as f:
            json.dump(state, f)
        self.ok("done", "s1", "retro")
        self.assertEqual(self.state()["finishedAt"], "2026-01-02T03:04:05+00:00")

    def test_a_step_done_under_another_version_adds_it(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main", "--kind", "fix", "--title", "Models")
        self.env = other_version(self.env, os.path.join(self.tmp.name, "newer"), "9.9.9")
        self.ok("done", "s1", "explore")
        self.assertEqual(self.state()["jigVersions"][1:], [{"version": "9.9.9", "phase": "tickets"}])

    def test_a_start_without_a_kind_or_a_title_starts_nothing(self):
        for given in ([], ["--kind", "fix"], ["--title", "Models"]):
            r = subprocess.run([sys.executable, test_drive.DRIVE, "start", "s1", "--tickets", self.tickets, "--base",
                                "main", *given, "--repo", self.root], capture_output=True, text=True, env=self.env)
            self.assertNotEqual(r.returncode, 0, given)
            self.assertIn("--kind", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.runs, "s1-state.json")))

    def test_a_kind_off_the_list_starts_nothing(self):
        r = self.drive("start", "s1", "--tickets", self.tickets, "--base", "main", "--kind", "spike")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(", ".join(KINDS), r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.runs, "s1-state.json")))


if __name__ == "__main__":
    unittest.main()
