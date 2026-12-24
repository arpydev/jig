"""Tests for `jig claim` after an interruption: what a retry reuses, and what it leaves alone and names.

A crash is real: a stand-in `git`, or the worktree setup command, kills the claiming process at the
step under test. Every run here is in a temporary repository.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_claim  # noqa: E402
import test_drive  # noqa: E402

setUpModule, git = test_claim.setUpModule, test_drive.git
GIT = shutil.which("git")
KILL = "kill -9 $PPID"
DIE = f"{KILL}; exit 1"


class Recovery(test_claim.ClaimRepo):
    def with_git(self, fault):
        """An environment whose `git worktree add` runs the shell lines in fault first."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "git")
        with open(path, "w") as f:
            f.write(f'#!/bin/sh\nif [ "$1 $2" = "worktree add" ]; then\n{fault}\nfi\nexec "{GIT}" "$@"\n')
        os.chmod(path, 0o755)
        return dict(test_drive.ENV, PATH=tmp.name + os.pathsep + os.environ["PATH"])

    def crash(self, fault=None):
        r = self.claim("1", env=self.with_git(fault) if fault else None)
        self.assertEqual((r.returncode, r.stdout), (-9, ""), r.stderr)
        self.assertEqual(self.ticket()["status"], "pending")

    def setup_command(self, command):
        self.write(".claude/workflow.json", json.dumps(dict(test_drive.SETTINGS, worktreeSetup=command)))

    def recovered(self, base=None):
        out = self.claimed("1")
        ticket = self.ticket()
        base = base or self.tip()
        self.assertEqual((ticket["status"], ticket["branch"], ticket["worktree"], ticket["baseCommit"]),
                         ("running", "claude/s1-1", self.path(), base))
        self.assertNotIn("claim", ticket)
        self.assertEqual(self.tip("HEAD", self.path()), base)
        self.assertEqual(git("status", "--porcelain", cwd=self.path()), "")
        self.assertTrue(os.path.exists(os.path.join(self.path(), "setup-ran")))
        return out

    def stopped(self, *found):
        """The retry names what it found, and changes neither the state nor the repository."""
        before = self.everything()
        why = self.refused("1")
        for text in (*found, "Nothing was changed."):
            self.assertIn(text, why)
        self.assertEqual(self.everything(), before)

    def everything(self):
        files = {}
        for folder, names, found in os.walk(os.path.dirname(self.root)):
            if ".git" in names:
                names.remove(".git")
            files[folder] = None
            for name in found:
                if not name.endswith(".lock"):
                    with open(os.path.join(folder, name), "rb") as f:
                        files[os.path.join(folder, name)] = f.read()
        return files, git("for-each-ref", cwd=self.root), git("worktree", "list", "--porcelain", cwd=self.root)

    def advance(self):
        self.write("later.txt", "later\n", base=self.state()["worktree"], commit=True)

    def test_a_crash_before_git_creates_anything_starts_again_from_the_current_tip(self):
        self.start()
        self.crash(DIE)
        self.assertFalse(os.path.exists(self.path()))
        self.advance()
        self.assertNotIn("interrupted", self.recovered())

    def test_drive_worktree_taking_the_ticket_over_leaves_no_claim(self):
        self.start()
        self.crash(DIE)
        self.assertIn("claim", self.ticket())
        self.jig_ok("claim", "s1", "1")
        self.assertEqual(self.ticket()["status"], "running")
        self.assertNotIn("claim", self.ticket())

    def test_a_crash_between_the_branch_and_the_worktree_uses_the_branch(self):
        self.start()
        self.crash(f'"{GIT}" branch claude/s1-1 claude/s1\n{DIE}')
        self.assertIn("reused the branch an interrupted claim left", self.recovered())

    def test_a_crash_after_git_creates_the_worktree_reuses_it(self):
        self.start()
        self.crash(f'"{GIT}" "$@"\n{DIE}')
        inode = os.stat(self.path()).st_ino
        self.assertIn("start 1:", self.jig_ok("next", "s1"))
        out = self.recovered()
        self.assertIn("reused the worktree an interrupted claim left", out)
        self.assertNotIn("has moved on", out)
        self.assertEqual(os.stat(self.path()).st_ino, inode)

    def test_a_crash_before_the_state_is_saved_reuses_the_worktree(self):
        self.start()
        self.setup_command(KILL)
        self.crash()
        self.setup_command(test_drive.SETTINGS["worktreeSetup"])
        self.assertIn("reused the worktree", self.recovered())

    def test_a_state_that_cannot_be_saved_leaves_a_claim_that_can_be_repeated(self):
        self.start()
        blocker = os.path.join(self.runs, "s1-state.json.tmp")
        self.setup_command(f"mkdir '{blocker}'")
        self.assertIn("s1-state.json", self.refused("1"))
        self.assertEqual(self.ticket()["status"], "pending")
        os.rmdir(blocker)
        self.setup_command(test_drive.SETTINGS["worktreeSetup"])
        self.recovered()

    def test_a_failed_setup_can_be_repeated(self):
        self.start()
        self.setup_command("echo no network; exit 3")
        why = self.refused("1")
        self.assertIn(f"worktreeSetup failed in {self.path()}", why)
        self.assertIn("no network", why)
        self.setup_command(test_drive.SETTINGS["worktreeSetup"])
        self.recovered()

    def test_a_failed_setup_that_left_files_is_finished_once_they_are_cleared(self):
        self.start()
        self.setup_command("touch half-done; exit 3")
        self.refused("1")
        self.setup_command(test_drive.SETTINGS["worktreeSetup"])
        self.assertIn("half-done", self.refused("1"))
        os.remove(os.path.join(self.path(), "half-done"))
        self.recovered()

    def test_a_retry_waits_for_the_git_its_crashed_claim_left_running(self):
        self.start()
        self.crash(f"{KILL}\nsleep 1")
        self.assertFalse(os.path.exists(self.path()))
        self.assertIn("reused the worktree", self.recovered())

    def test_a_reused_worktree_behind_the_integration_branch_says_so(self):
        self.start()
        base = self.tip()
        self.crash(f'"{GIT}" "$@"\n{DIE}')
        self.advance()
        self.assertIn("claude/s1 has moved on since", self.recovered(base))

    def test_a_finished_claim_is_not_made_twice(self):
        self.start()
        self.claimed("1")
        self.assertEqual(self.refused("1"), "ticket 1 is running, not pending\n")

    def test_changed_files_in_the_worktree_stop_the_retry(self):
        self.start()
        self.crash(f'"{GIT}" "$@"\n{DIE}')
        git("config", "status.showUntrackedFiles", "no", cwd=self.root)
        self.write("mine.txt", "work", base=self.path())
        self.stopped(self.path(), "mine.txt")

    def test_a_half_written_worktree_stops_the_retry_with_a_short_list(self):
        self.start()
        for n in range(12):
            self.write(f"many/{n:02}.txt", "x", base=self.state()["worktree"], commit=True)
        self.crash(f'"{GIT}" worktree add -q --no-checkout -b claude/s1-1 "{self.path()}" claude/s1\n{DIE}')
        self.stopped(self.path(), "many/07.txt", "and 4 more")
        self.assertNotIn("many/08.txt", self.refused("1"))

    def test_a_commit_in_the_worktree_stops_the_retry(self):
        self.start()
        self.crash(f'"{GIT}" "$@"\n{DIE}')
        self.write("mine.txt", "work", base=self.path(), commit=True)
        self.stopped(self.path(), self.tip("HEAD", self.path())[:7])

    def test_another_branch_in_the_worktree_stops_the_retry(self):
        self.start()
        self.crash(f'"{GIT}" "$@"\n{DIE}')
        git("switch", "-q", "-c", "mine", cwd=self.path())
        self.stopped(self.path(), "mine")

    def test_a_branch_that_moved_stops_the_retry(self):
        self.start()
        self.advance()
        moved = self.tip()
        self.crash(f'"{GIT}" branch claude/s1-1 claude/s1~1\n{DIE}')
        self.assertNotEqual(self.tip("claude/s1-1"), moved)
        self.stopped("claude/s1-1", self.tip("claude/s1-1")[:7])

    def test_the_branch_checked_out_elsewhere_stops_the_retry(self):
        self.start()
        self.crash(DIE)
        other = os.path.join(self.worktrees, "other")
        git("worktree", "add", "-q", "-b", "claude/s1-1", other, "claude/s1", cwd=self.root)
        self.stopped("claude/s1-1", other)

    def test_a_worktree_whose_folder_is_gone_stops_the_retry(self):
        self.start()
        self.crash(f'"{GIT}" "$@"\n{DIE}')
        shutil.rmtree(self.path())
        self.stopped(self.path(), "folder is gone")

    def test_a_plain_folder_in_the_way_stops_the_retry(self):
        self.start()
        self.crash(DIE)
        self.write("mine.txt", "work", base=self.path())
        self.stopped(self.path(), "isn't a worktree")

    def test_a_branch_or_worktree_no_claim_recorded_is_never_adopted(self):
        self.start()
        git("branch", "claude/s1-1", "claude/s1", cwd=self.root)
        self.stopped("claude/s1-1", "no claim")
        git("worktree", "add", "-q", self.path(), "claude/s1-1", cwd=self.root)
        self.stopped(self.path(), "no claim")
        self.assertNotIn("claim", self.ticket())

    def test_a_damaged_claim_record_is_refused(self):
        self.start()
        self.edit_state(lambda s: s["tickets"]["1"].update(claim={"branch": "b"}))
        self.stopped("claim record")

    def test_unrelated_branches_worktrees_and_files_survive_a_crash_and_its_retry(self):
        self.start()
        other = os.path.join(self.worktrees, "mine")
        git("worktree", "add", "-q", "-b", "mine", other, "main", cwd=self.root)
        self.write("half-done.txt", "work", base=other)
        self.write("notes.txt", "work")
        files, refs, trees = self.everything()
        self.crash(f'"{GIT}" "$@"\n{DIE}')
        self.recovered()
        after, refs_after, trees_after = self.everything()
        ours = (self.runs, self.path())
        self.assertEqual({p: after.get(p) for p in files if not p.startswith(ours)},
                         {p: files[p] for p in files if not p.startswith(ours)})
        self.assertEqual([r for r in refs_after.splitlines() if "claude/s1-1" not in r], refs.splitlines())
        self.assertLessEqual(set(trees.split("\n\n")), set(trees_after.split("\n\n")))


if __name__ == "__main__":
    unittest.main()
