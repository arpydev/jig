"""Tests for a merge that was interrupted, and for work someone adds to the integration worktree while one runs.

A crash is real: a stand-in `git`, or a kill while the checks wait, ends the merging process at the step under test.
"""
import os
import signal
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_claim_recovery  # noqa: E402
import test_drive  # noqa: E402
import test_transition_merge  # noqa: E402

setUpModule, git, both = jig_binary.setUpModule, test_drive.git, test_transition_merge.both
GIT, DIE = test_claim_recovery.GIT, test_claim_recovery.DIE
AFTER = f'"{GIT}" "$@"; {DIE}'
BRIEFLY = "for n in 1 2 3 4 5 6 7 8 9 10; do sleep 0.1; done"


class Interrupted(test_transition_merge.Merging):
    def with_git(self, command, fault):
        """An environment whose `git <command>` runs the shell lines in fault first."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = self.write("git", f'#!/bin/sh\ncase " $* " in *" {command} "*) {fault};; esac\nexec "{GIT}" "$@"\n', base=tmp.name)
        os.chmod(path, 0o755)
        return dict(self.env, PATH=tmp.name + os.pathsep + self.env["PATH"])

    def crash(self, way, command, fault=DIE):
        r = self.run_it(way, "merge", "s1", "1", "--approved", env=self.with_git(command, fault))
        self.assertEqual((r.returncode, r.stdout), (-signal.SIGKILL, ""), r.stderr)
        self.assertEqual((self.ticket()["status"], self.ticket()["merged"]), ("pass", None))

    def carried_on(self):
        return f"1: carrying on with the merge an interruption left at {self.tip()[:7]}\n"

    def tidy_on_commit(self):
        """A commit hook that adds to what is being committed, as a formatter would."""
        hook = self.write(".git/hooks/pre-commit", "#!/bin/sh\necho tidy > tidy.txt\ngit add tidy.txt\n")
        os.chmod(hook, 0o755)

    def checking(self, way="jig", tidied=False):
        """A merge caught while its checks run in the integration worktree."""
        self.waiting(where="integration")
        self.write("src/model/a.py", "a = 1\n", base=self.path(), commit=True)
        self.report()
        if tidied:
            self.tidy_on_commit()
        return self.begin(way, "1", "--approved", command="merge")

    def released(self, call, code=0):
        self.write("release", "")
        out, err = call.communicate(timeout=30)
        self.assertEqual(call.returncode, code, out + err)
        return out + err

    def stops(self, way, *found):
        """A merge that stops, names what it found, and leaves the branch, the files and the ticket as they were."""
        kept = self.everything()
        r = self.run_it(way, "merge", "s1", "1", "--approved")
        self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)
        for text in (*found, "Nothing was changed.", "then run `~/.jig/bin/jig merge s1 1` again"):
            self.assertIn(text, r.stderr)
        self.assertEqual(self.everything(), kept)

    def everything(self):
        files = {}
        for folder, names, found in os.walk(self.place()):
            for name in found:
                with open(os.path.join(folder, name), "rb") as f:
                    files[os.path.join(folder, name)] = f.read()
        return files, git("for-each-ref", cwd=self.root), self.changes(), self.state()


class BeforeTheChecks(Interrupted):
    @both
    def test_a_crash_before_the_commit_starts_again(self, way):
        for command, fault in (("merge-tree", DIE), ("read-tree", DIE), ("read-tree", AFTER), ("commit", DIE)):
            with self.subTest(command, after=fault == AFTER):
                self.tearDown()
                self.setUp()
                self.passing()
                self.crash(way, command, fault)
                self.assertEqual(self.subjects(), [])
                out = self.says(way, "merge", "s1", "1")
                self.assertEqual(out, self.merged())
                self.is_merged()

    @both
    def test_a_crash_after_the_commit_carries_on_from_it(self, way):
        self.passing()
        self.crash(way, "commit", AFTER)
        commit = self.tip()
        self.assertEqual(self.subjects(), ["Model (#1)"])
        self.assertIn("ready to merge: 1", self.jig_ok("next", "s1"))
        self.assertEqual(self.says(way, "merge", "s1", "1"), self.carried_on() + self.merged())
        self.is_merged()
        self.assertEqual(self.tip(), commit)

    def test_a_retry_waits_for_a_commit_that_outlived_the_first(self):
        self.passing()
        self.crash("jig", "commit", f"{test_claim_recovery.KILL}; {BRIEFLY}")
        self.assertEqual(self.says("jig", "merge", "s1", "1"), self.carried_on() + self.merged())
        self.is_merged()

    def test_the_level_that_let_it_through_is_the_one_recorded(self):
        self.level(1)
        self.passing()
        r = self.run_it("jig", "merge", "s1", "1", env=self.with_git("commit", AFTER))
        self.assertEqual(r.returncode, -signal.SIGKILL)
        self.level(0)
        self.says("jig", "merge", "s1", "1")
        self.is_merged(by="autonomy level")
        self.assertEqual(self.decisions().count("passed the merge checkpoint"), 1)

    @both
    def test_a_ticket_branch_that_changed_after_the_crash_is_merged_afresh_and_asked_about(self, way):
        for command, fault in (("commit", DIE), ("commit", AFTER)):
            with self.subTest(after=fault == AFTER):
                self.tearDown()
                self.setUp()
                self.passing()
                self.crash(way, command, fault)
                self.write("src/model/b.py", "b = 1\n", base=self.path(), commit=True)
                self.says(way, "merge", "s1", "1", "--approved", code=3, out="", err=self.asks(changed=True))
                self.not_merged("pass")
                self.says(way, "merge", "s1", "1", "--approved")
                self.is_merged()
                self.assertTrue(os.path.exists(os.path.join(self.place(), "src/model/b.py")))

    def test_work_found_after_a_crash_stops_the_retry_and_is_named(self):
        def edit():
            self.write(".gitignore", "mine\n", base=self.place())

        def commit():
            self.write("mine.txt", "mine\n", base=self.place(), commit=True)

        def switch():
            git("switch", "-qc", "mine", cwd=self.place())

        for fault in (DIE, AFTER):
            for work, found in ((edit, " M .gitignore"), (commit, "change mine.txt"), (switch, "is on mine, not claude/s1")):
                with self.subTest(work.__name__, after=fault == AFTER):
                    self.tearDown()
                    self.setUp()
                    self.passing()
                    self.crash("jig", "commit", fault)
                    work()
                    self.stops("jig", found, "ticket 1 can't merge: ")

    def test_a_message_git_or_a_hook_changed_is_still_known_after_a_crash(self):
        for title, prefix, subject in (("Model", "ABC-1: ", "ABC-1: Model (#1)"), ("Model  \n\n\nand form ", "", "Model")):
            with self.subTest(title):
                self.tearDown()
                self.setUp()
                self.start([{"id": "1", "title": title, "touches": ["src/model"]}])
                self.passing()
                hook = self.write(".git/hooks/commit-msg", f'#!/bin/sh\nsed -i.bak "1s/^/{prefix}/" "$1"\n')
                os.chmod(hook, 0o755)
                self.crash("jig", "commit", AFTER)
                self.assertEqual(self.says("jig", "merge", "s1", "1"), self.carried_on() + self.merged())
                self.is_merged(commits=(subject,))

    def test_a_merge_commit_someone_rewrote_is_not_taken_for_it(self):
        self.passing()
        self.crash("jig", "commit", AFTER)
        git("commit", "-q", "--amend", "-m", "Mine", cwd=self.place())
        self.stops("jig", f'claude/s1 is at {self.tip()[:7]} "Mine", not ')

    def test_another_ticket_waits_for_an_interrupted_merge_that_left_something(self):
        self.passing()
        self.passing("2", "src/form/a.py")
        self.crash("jig", "commit", AFTER)
        self.says("jig", "merge", "s1", "2", "--approved", code=1, out="",
                  err="ticket 1's merge was interrupted: finish it first with `~/.jig/bin/jig merge s1 1`\n")
        self.says("jig", "merge", "s1", "1")
        self.says("jig", "merge", "s1", "2", "--approved")
        self.is_merged("2", commits=("Form (#2)", "Model (#1)"))

    def test_another_ticket_merges_when_the_interrupted_one_left_nothing(self):
        self.passing()
        self.passing("2", "src/form/a.py")
        self.crash("jig", "read-tree")
        self.says("jig", "merge", "s1", "2", "--approved")
        self.says("jig", "merge", "s1", "1")
        self.is_merged(commits=("Model (#1)", "Form (#2)"))

    def test_a_replanned_ticket_carries_on_without_its_flag(self):
        self.passing(result="ISSUES")
        self.edit_state(lambda s: s["tickets"]["1"].update(replannedAfter=s["tickets"]["1"]["report"]))
        r = self.run_it("jig", "merge", "s1", "1", "--approved", "--replanned", env=self.with_git("commit", AFTER))
        self.assertEqual(r.returncode, -signal.SIGKILL)
        self.assertIn("ready to merge: 1", self.jig_ok("next", "s1"))
        self.assertNotIn("fix agent needed", self.jig_ok("next", "s1"))
        self.says("jig", "merge", "s1", "1")
        self.is_merged()

    def test_a_damaged_record_stops_it(self):
        self.passing()
        self.crash("jig", "commit", AFTER)
        self.edit_state(lambda s: s["tickets"]["1"]["merging"].pop("onto"))
        self.says("jig", "merge", "s1", "1", code=1, out="",
                  err="ticket 1 can't merge: its merge record in the run's state is damaged\n")
        self.assertEqual(self.subjects(), ["Model (#1)"])


class DuringTheChecks(Interrupted):
    @both
    def test_killed_then_run_again_it_checks_the_same_commit(self, way):
        self.kill(self.checking(way), group=True)
        self.assertEqual((self.ticket()["status"], self.passed()), ("pass", [self.tip("main^{tree}")]))
        self.write("release", "")
        self.assertEqual(self.says(way, "merge", "s1", "1"), self.carried_on() + self.merged())
        self.is_merged()
        self.assertEqual(self.ran(), 2)

    def test_a_commit_a_hook_added_to_is_still_known_after_a_crash(self):
        self.kill(self.checking(tidied=True), group=True)
        self.write("release", "")
        self.assertEqual(self.says("jig", "merge", "s1", "1"), self.carried_on() + self.merged())
        self.is_merged()

    def test_a_retry_waits_for_checks_that_outlived_the_first(self):
        self.kill(self.checking(), group=False)
        again = self.popen(*self.call("jig", "merge", "s1", "1"))
        self.still_waiting(again)
        self.assertEqual(self.ran(), 1)
        self.released(again)
        self.is_merged()

    def test_other_commands_carry_on_and_see_a_ticket_that_is_not_merged(self):
        call = self.checking()
        base = self.tip("main")
        self.assertEqual(self.ticket()["status"], "pass")
        self.claimed("2")
        self.assertEqual((self.ticket("2")["baseCommit"], self.tip("HEAD", self.path("2"))), (base, base),
                         "it is cut from the last commit that passed")
        self.ok("started", "s1", "1", "--agent", "a1")
        self.ok("note", "s1", "open", "look at the form")
        self.says("jig", "report", "s1", "1", self.write("r.md", "ISSUES\n"), code=1, out="",
                  err="ticket 1 is being merged, so it takes no report: finish that with `~/.jig/bin/jig merge s1 1`\n")
        self.assertIsNone(call.poll())
        self.released(call)
        self.is_merged()
        self.assertEqual((self.ticket()["agents"], self.state()["notes"][0]["text"], self.ticket("2")["status"]),
                         (["a1"], "look at the form", "running"))

    def test_other_merges_wait_for_it(self):
        self.passing("2", "src/form/a.py", checks="true")
        self.claimed("1")
        self.hold_again()
        self.use(test_transition_merge.test_transition_checks.WAITS.format(main=self.root, where="integration"))
        self.write("src/model/a.py", "a = 1\n", base=self.path(), commit=True)
        self.report()
        first = self.begin("jig", "1", "--approved", command="merge")
        others = [self.popen(*self.call("jig", "merge", "s1", "2", "--approved")),
                  self.popen(*self.call("jig", "merge", "s1", "1"))]
        for other in others:
            self.still_waiting(other)
        self.released(first)
        for other, code in zip(others, (0, 1)):
            other.communicate(timeout=30)
            self.assertEqual(other.returncode, code)
        self.is_merged("2", commits=("Form (#2)", "Model (#1)"))

    def test_a_state_that_cannot_be_saved_leaves_a_merge_that_can_be_finished(self):
        call = self.checking()
        blocker = os.path.join(self.runs, "s1-state.json.tmp")
        os.mkdir(blocker)
        self.released(call, code=1)
        os.rmdir(blocker)
        self.assertEqual(self.ticket()["status"], "pass")
        self.says("jig", "merge", "s1", "1")
        self.is_merged()


class FailedChecks(Interrupted):
    @both
    def test_a_crash_around_the_undo_counts_one_fix(self, way):
        for fault in (DIE, AFTER):
            with self.subTest(after=fault == AFTER):
                self.tearDown()
                self.setUp()
                self.passing(rel="broken")
                self.crash(way, "checkout", fault)
                self.assertEqual(self.ticket()["fixes"], 0)
                r = self.run_it(way, "merge", "s1", "1")
                self.assertEqual(r.returncode, 1)
                self.assertIn("checks failed after merging 1, so the merge was undone", r.stderr)
                self.not_merged("issues")
                self.assertEqual(self.ticket()["fixes"], 1)

    def test_a_commit_hook_that_reformats_is_undone_with_the_merge(self):
        self.passing(rel="broken")
        self.tidy_on_commit()
        self.assertEqual(self.run_it("jig", "merge", "s1", "1", "--approved").returncode, 1)
        self.not_merged("issues")


class SomeoneElsesWork(Interrupted):
    """What the developer adds to the integration worktree while the checks run is never lost."""

    def stopped(self, call, word, *found):
        said = self.released(call, code=1)
        for text in (f"checks {word} after merging 1, but ", *found, "then run `~/.jig/bin/jig merge s1 1` again"):
            self.assertIn(text, said)
        self.assertEqual((self.ticket()["status"], self.ticket()["fixes"], self.ticket()["merged"]), ("pass", 0, None))

    def test_a_commit_stops_it_whether_or_not_the_checks_pass(self):
        for broken in (False, True):
            with self.subTest(broken=broken):
                self.tearDown()
                self.setUp()
                call = self.checking()
                commit = self.tip()
                self.write("broken" if broken else "mine.txt", "mine\n", base=self.place(), commit=True)
                mine = self.tip()
                self.stopped(call, "FAILED" if broken else "passed", f"claude/s1 is at {mine[:7]} \"change ", f"not {commit[:7]}")
                self.assertEqual(self.tip(), mine)
                self.stops("jig", f"claude/s1 is at {mine[:7]}")
                git("branch", "mine", cwd=self.place())
                git("reset", "-q", "--hard", commit, cwd=self.place())
                self.says("jig", "merge", "s1", "1")
                self.is_merged()

    def test_an_edit_stops_it_when_the_checks_pass(self):
        call = self.checking()
        self.write("src/model/a.py", "mine\n", base=self.place())
        self.stopped(call, "passed", " M src/model/a.py")
        self.assertEqual(self.saved(self.place(), "src/model/a.py"), "mine\n")
        git("checkout", "-q", "src/model/a.py", cwd=self.place())
        self.says("jig", "merge", "s1", "1")
        self.is_merged()

    def test_an_edit_is_kept_in_full_in_a_stash_when_the_checks_fail(self):
        call = self.checking()
        commit = self.tip()
        self.write("src/model/a.py", "staged\n", base=self.place())
        self.write("added.txt", "added\n", base=self.place())
        git("add", ".", cwd=self.place())
        self.write("src/model/a.py", "mine\n", base=self.place())
        os.remove(os.path.join(self.place(), ".gitignore"))
        edited = self.everything()[0], self.changes(), git("diff", "--cached", cwd=self.place())
        self.write("broken", "", base=self.place())
        self.assertIn("so the merge was undone", self.released(call, code=1))
        self.assertEqual((self.ticket()["status"], self.ticket()["fixes"], self.changes()), ("issues", 1, "?? broken"))
        os.remove(os.path.join(self.place(), "broken"))
        git("checkout", "-q", "--detach", commit, cwd=self.place())
        git("stash", "apply", "-q", "--index", cwd=self.place())
        self.assertEqual((self.everything()[0], self.changes(), git("diff", "--cached", cwd=self.place())), edited)

    def test_a_branch_put_back_while_they_ran_is_not_called_merged(self):
        call = self.checking()
        git("reset", "-q", "--hard", "HEAD^", cwd=self.place())
        self.stopped(call, "passed", "is no longer on claude/s1")
        self.says("jig", "merge", "s1", "1")
        self.is_merged()

    def test_a_new_file_is_left_where_it_is_when_the_merge_is_undone(self):
        call = self.checking()
        self.write("broken", "mine\n", base=self.place())
        self.assertIn("so the merge was undone", self.released(call, code=1))
        self.assertEqual((self.ticket()["status"], self.subjects()), ("issues", []))
        self.assertEqual((self.saved(self.place(), "broken"), self.changes()), ("mine\n", "?? broken"))

    def test_a_file_the_undo_would_write_over_stops_it(self):
        for ignored in (False, True):
            with self.subTest(ignored=ignored):
                self.tearDown()
                self.setUp()
                self.write("old.txt", "old\n", commit=True)
                self.start(checks="test -e old.txt || { echo mine > old.txt; false; }")
                self.claimed("1")
                git("rm", "-q", "old.txt", cwd=self.path())
                self.write(".gitignore", "data/\nold.txt\n" if ignored else "data/\n", base=self.path())
                git("commit", "-qam", "drop it", cwd=self.path())
                self.report()
                r = self.run_it("jig", "merge", "s1", "1", "--approved")
                self.assertEqual(r.returncode, 1)
                self.assertIn("checks FAILED after merging 1, but ", r.stderr)
                self.assertIn("old.txt", r.stderr)
                self.assertEqual((self.saved(self.place(), "old.txt"), self.subjects()), ("mine\n", ["Model (#1)"]))
                self.assertEqual((self.ticket()["status"], self.ticket()["fixes"]), ("pass", 0))

    def test_a_commit_on_the_ticket_branch_is_not_left_out(self):
        call = self.checking()
        self.write("src/model/b.py", "b = 1\n", base=self.path(), commit=True)
        self.assertIn("claude/s1-1 changed while its merge was checked, so the merge was undone. Run `~/.jig/bin/jig merge "
                      "s1 1` again\n", self.released(call, code=1))
        self.not_merged("pass")
        self.says("jig", "merge", "s1", "1", code=3, err=self.asks(changed=True))
        self.says("jig", "merge", "s1", "1", "--approved")
        self.is_merged()


if __name__ == "__main__":
    unittest.main()
