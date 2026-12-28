"""Tests for what changes under a merge: files its own checks rewrite, and a ticket branch that moved on after its report."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_drive  # noqa: E402
import test_transition_merge  # noqa: E402
import test_transition_merge_recovery  # noqa: E402

setUpModule, git, both = jig_binary.setUpModule, test_drive.git, test_transition_merge.both
ON_THE_MERGE = "test ! -e src/model/a.py || {{ {}; }}"


class Changes(test_transition_merge_recovery.Interrupted):
    def stashes(self):
        return git("stash", "list", "--format=%gs", cwd=self.root).splitlines()

    def stash_name(self, commit, tid="1"):
        return f"jig: changes when the checks failed on {commit[:7]}, ticket {tid} of s1"

    def merging_commit(self):
        return self.ticket()["merging"]["commit"]

    def fails(self, *found, way="jig"):
        r = self.run_it(way, "merge", "s1", "1", "--approved")
        self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)
        for text in found:
            self.assertIn(text, r.stderr)
        return r.stderr


class RewrittenByFailingChecks(Changes):
    CHECKS = ON_THE_MERGE.format("echo generated > .gitignore; false")
    DIFFERENT_EACH_TIME = ON_THE_MERGE.format("echo $$ > .gitignore; false")

    @both
    def test_the_merge_is_undone_and_counted_and_the_changes_are_in_a_named_stash(self, way):
        self.passing(checks=self.CHECKS)
        said = self.fails("checks failed after merging 1, so the merge was undone", way=way)
        self.not_merged("issues")
        self.assertEqual(self.ticket()["fixes"], 1)
        stash, = self.stashes()
        name = stash.removeprefix("On claude/s1: ")
        self.assertRegex(name, "^" + self.stash_name("." * 7) + "$")
        self.assertIn(f"The changes to tracked files in the integration worktree are in the git stash \"{name}\".", said)
        self.assertEqual(git("show", "stash@{0}:.gitignore", cwd=self.root), "generated")
        self.assertTrue(said.endswith(f"Start a fix agent in {self.path()}.\n"), said)

    def test_other_tickets_merge_and_a_fixed_one_does_too(self):
        self.passing(checks=self.CHECKS)
        self.passing("2", "src/form/a.py")
        self.fails()
        self.says("jig", "merge", "s1", "2", "--approved")
        git("mv", "src/model/a.py", "src/model/b.py", cwd=self.path())
        git("commit", "-qm", "fix", cwd=self.path())
        self.report()
        self.says("jig", "merge", "s1", "1", code=3, err=self.asks(changed=True))
        self.says("jig", "merge", "s1", "1", "--approved")
        self.is_merged(commits=("Model (#1)", "Form (#2)"))

    def test_each_failure_has_a_stash_of_its_own_and_the_last_blocks(self):
        self.passing(checks=self.DIFFERENT_EACH_TIME)
        for n, status in enumerate(("issues", "issues", "blocked"), 1):
            self.edit_state(lambda s: s["tickets"]["1"].update(status="pass"))
            self.fails()
            self.not_merged(status)
            self.assertEqual(len(self.stashes()), n)

    def test_checks_that_change_nothing_leave_no_stash(self):
        self.passing(rel="broken")
        self.assertNotIn("stash", self.fails("so the merge was undone"))
        self.assertEqual(self.stashes(), [])

    def test_a_stash_that_fails_or_leaves_changes_stops_it_with_everything_in_place(self):
        for fault, why in (("echo no room >&2; exit 1", "no room"), ("exit 0", "changes are still there")):
            with self.subTest(why):
                self.tearDown()
                self.setUp()
                self.passing(checks=self.CHECKS)
                r = self.run_it("jig", "merge", "s1", "1", "--approved", env=self.with_git("stash", fault))
                self.assertEqual(r.returncode, 1)
                for text in ("checks FAILED after merging 1, but ", why, " M .gitignore", "Nothing there was changed."):
                    self.assertIn(text, r.stderr)
                self.assertEqual((self.saved(self.place(), ".gitignore"), self.changes()), ("generated\n", "M .gitignore"))
                self.assertEqual((self.subjects(), self.stashes()), (["Model (#1)"], []))
                self.assertEqual((self.ticket()["status"], self.ticket()["fixes"], self.tip()),
                                 ("pass", 0, self.merging_commit()))

    def test_a_file_git_cannot_stash_stops_it_with_everything_in_place(self):
        self.passing(checks=ON_THE_MERGE.format("echo mine > new.txt; git add -N new.txt; echo generated > .gitignore; false"))
        self.fails("They can't be stashed: git stash push", " M .gitignore\n A new.txt")
        self.assertEqual((self.saved(self.place(), "new.txt"), self.saved(self.place(), ".gitignore")), ("mine\n", "generated\n"))
        self.assertEqual((self.changes(), self.stashes(), self.ticket()["fixes"]), ("M .gitignore\n A new.txt", [], 0))

    def test_an_undo_that_cannot_be_done_after_the_stash_says_where_the_changes_are(self):
        self.write("old.txt", "old\n", commit=True)
        self.start(checks="test -e old.txt || { echo mine > old.txt; echo generated > .gitignore; false; }")
        self.claimed("1")
        git("rm", "-q", "old.txt", cwd=self.path())
        git("commit", "-qm", "drop it", cwd=self.path())
        self.report()
        said = self.fails("the merge can't be undone", "old.txt")
        self.assertIn(f"The changes to tracked files in the integration worktree are in the git stash \"{self.stash_name(self.tip())}\".", said)
        self.assertEqual((self.saved(self.place(), "old.txt"), self.ticket()["fixes"]), ("mine\n", 0))
        self.assertEqual(git("show", "stash@{0}:.gitignore", cwd=self.root), "generated")

    @both
    def test_a_crash_after_the_stash_loses_nothing_and_counts_one_fix(self, way):
        self.passing(checks=self.DIFFERENT_EACH_TIME)
        self.crash(way, "checkout")
        self.assertEqual((len(self.stashes()), self.ticket()["fixes"], self.changes()), (1, 0, ""))
        r = self.run_it(way, "merge", "s1", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("so the merge was undone", r.stderr)
        self.not_merged("issues")
        self.assertEqual((len(self.stashes()), self.ticket()["fixes"]), (2, 1))


class RewrittenByPassingChecks(Changes):
    @both
    def test_it_stops_untouched_and_the_way_on_it_gives_works(self, way):
        self.passing(checks=ON_THE_MERGE.format("echo generated > .gitignore"))
        self.fails("checks passed after merging 1, but ", " M .gitignore", "Nothing there was changed.",
                   "The checks or the setup may have made these changes: if so, commit them on ticket 1's branch and discard "
                   "them here, then run `~/.jig/bin/jig merge s1 1` again.", way=way)
        self.assertEqual((self.saved(self.place(), ".gitignore"), self.changes()), ("generated\n", "M .gitignore"))
        self.assertEqual((self.stashes(), self.tip(), self.ticket()["status"], self.ticket()["fixes"]),
                         ([], self.merging_commit(), "pass", 0))
        self.write(".gitignore", "generated\n", base=self.path(), commit=True)
        git("checkout", "-q", "--", ".", cwd=self.place())
        self.says(way, "merge", "s1", "1", code=3, err=self.asks(changed=True))
        self.says(way, "merge", "s1", "1", "--approved")
        self.is_merged()


class CommitsAfterTheReport(Changes):
    def level_1(self, result="PASS"):
        self.level(1)
        self.passing(result=result)

    def add_a_commit(self):
        self.write("src/model/b.py", "b = 1\n", base=self.path(), commit=True)

    @both
    def test_a_ticket_that_moved_on_is_asked_about_at_level_1(self, way):
        self.level_1()
        self.add_a_commit()
        for _ in range(2):
            self.says(way, "merge", "s1", "1", code=3, out="", err=self.asks(unreported=True, level=1))
            self.not_merged("pass")
        self.assertEqual(self.decisions(), "")
        self.says(way, "merge", "s1", "1", "--approved")
        self.is_merged()

    def test_an_answer_does_not_cover_the_next_commit(self):
        self.level_1()
        self.add_a_commit()
        self.says("jig", "merge", "s1", "1", code=3, err=self.asks(unreported=True, level=1))
        self.write("src/model/c.py", "c = 1\n", base=self.path(), commit=True)
        self.says("jig", "merge", "s1", "1", "--approved", code=3, err=self.asks(changed=True, level=1))
        self.not_merged("pass")

    def test_a_new_report_covers_it(self):
        self.level_1()
        self.add_a_commit()
        self.says("jig", "merge", "s1", "1", code=3, err=self.asks(unreported=True, level=1))
        self.report()
        self.says("jig", "merge", "s1", "1")
        self.is_merged(by="autonomy level")

    def test_the_gate_waits_for_the_answer_a_refused_merge_asked_for(self):
        self.level_1()
        self.add_a_commit()
        self.says("jig", "merge", "s1", "1", code=3, err=self.asks(unreported=True, level=1))
        self.says("jig", "gate", "s1", code=3, out="Waiting: the developer's yes to merge ticket 1.\n")

    def test_the_gate_waits_when_the_yes_was_for_an_older_commit(self):
        self.passing()
        self.says("jig", "merge", "s1", "1", code=3, err=self.asks())
        self.edit_state(lambda s: s["tickets"]["1"]["approval"].update(given=True))
        self.add_a_commit()
        self.report()
        self.says("jig", "gate", "s1", code=3, out="Waiting: the developer's yes to merge ticket 1.\n")

    def test_the_gate_stops_waiting_once_a_new_report_covers_the_commit(self):
        self.level_1()
        self.add_a_commit()
        self.says("jig", "merge", "s1", "1", code=3, err=self.asks(unreported=True, level=1))
        self.report()
        self.says("jig", "gate", "s1", out="Nothing waits for the developer in run s1.\n")

    def test_a_report_from_before_commits_were_saved_merges_as_it_did(self):
        self.level_1()
        self.add_a_commit()
        self.edit_state(lambda s: s["tickets"]["1"].pop("reportedCommit"))
        self.says("jig", "merge", "s1", "1")
        self.is_merged(by="autonomy level")

    def test_a_report_made_while_the_branch_was_gone_covers_no_commit(self):
        self.level_1()
        tip, ref = self.tip("claude/s1-1"), "refs/heads/claude/s1-1"
        git("update-ref", "-d", ref, cwd=self.root)
        self.report()
        git("update-ref", ref, tip, cwd=self.root)
        self.says("jig", "merge", "s1", "1", code=3, err=self.asks(unreported=True, level=1))

    def test_a_merge_on_a_new_plan_is_asked_about_too(self):
        self.level_1("ISSUES")
        self.edit_state(lambda s: s["tickets"]["1"].update(replannedAfter=s["tickets"]["1"]["report"]))
        self.add_a_commit()
        self.says("jig", "merge", "s1", "1", "--replanned", code=3,
                  err=self.asks(unreported=True, level=1, extra=" --replanned"))
        self.not_merged("issues")

    def test_a_commit_made_during_the_checks_is_asked_about_at_level_1(self):
        self.level(1)
        call = self.checking()
        self.add_a_commit()
        self.assertIn("so the merge was undone", self.released(call, code=1))
        self.says("jig", "merge", "s1", "1", code=3, err=self.asks(changed=True, level=1))


class CommitsWithTheMergesMessage(Changes):
    def test_one_with_another_tree_or_parent_is_not_taken_for_the_merge_after_a_crash(self):
        for args in (("--amend",), ("--allow-empty",)):
            with self.subTest(args):
                self.tearDown()
                self.setUp()
                self.passing()
                self.crash("jig", "commit", test_transition_merge_recovery.AFTER)
                if args == ("--amend",):
                    self.write("mine.txt", "mine\n", base=self.place())
                    git("add", "mine.txt", cwd=self.place())
                git("commit", "-q", *args, "-m", "Model (#1)", cwd=self.place())
                self.stops("jig", f'claude/s1 is at {self.tip()[:7]} "Model (#1)", not ')


if __name__ == "__main__":
    unittest.main()
