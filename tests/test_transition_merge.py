"""Tests for a ticket's merge: `jig merge`, and `drive.py merge`, which hands over to it.

Each allowed or refused merge goes through both. test_transition_merge_diagram.py covers the diagram rule, and
test_transition_merge_recovery.py interrupted merges and work found in the integration worktree, and
test_transition_merge_changes.py files the checks rewrite and commits made after the report.
"""
import functools
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_drive  # noqa: E402
import test_transition_checks  # noqa: E402

setUpModule, git = jig_binary.setUpModule, test_drive.git
WAYS = test_transition_checks.WAYS
FIRST = "First merge: if the tracker closes work through PRs, open the draft PR now (skill step 3).\n"
NEXT = "Next: `~/.jig/bin/jig next s1`\n"


def both(test):
    """Run a test through `jig` and through `drive.py`, each on a repository of its own."""
    @functools.wraps(test)
    def run(self):
        for n, way in enumerate(WAYS):
            if n:
                self.tearDown()
                self.setUp()
            with self.subTest(way):
                test(self, way)
    return run


class Merging(test_transition_checks.Waiting):
    """A run whose ticket 1 has reported PASS on one commit of its own."""

    def passing(self, tid="1", rel="src/model/a.py", text="a = 1\n", result="PASS", **settings):
        if not os.path.exists(os.path.join(self.runs, "s1-state.json")):
            self.start(**{"checks": "test ! -e broken", **settings})
        self.claimed(tid)
        self.write(rel, text, base=self.path(tid), commit=True)
        self.report(tid, result)

    def report(self, tid="1", result="PASS"):
        self.jig_ok("report", "s1", tid, self.write(f"r{tid}.md", f"{result}\n"))

    def level(self, n):
        self.write("data/grades.md", f"**Current autonomy level: {n}.**\n")

    def place(self):
        return self.state()["worktree"]

    def subjects(self, since="main"):
        return git("log", "--format=%s", f"{since}..claude/s1", cwd=self.root).splitlines()

    def changes(self):
        return git("status", "--porcelain", cwd=self.place())

    def decisions(self):
        path = os.path.join(self.runs, "s1-decisions.md")
        return self.saved(path) if os.path.exists(path) else ""

    def asks(self, tid="1", changed=False, unreported=False, extra="", level=0):
        ticket = self.ticket(tid)
        branch = f"claude/s1-{tid}"
        why = f"{branch} has changed since the developer was asked about it, so their answer doesn't cover it.\n"
        why = why if changed else f"{branch} has changed since its report, so the report doesn't cover it.\n"
        return ((why if changed or unreported else "") + f"autonomy level {level}: show the developer ticket {tid}, its report "
                f"({ticket['report']}), and `git diff --stat {ticket['baseCommit'][:7]}...{branch}`, then run "
                f"`~/.jig/bin/jig merge s1 {tid} --approved{extra}` on their yes\n")

    def merged(self, tid="1", checks="checks pass", first=True):
        return (f"{tid}: merged into claude/s1 as {self.tip()[:7]}; {checks}.\n" + (FIRST if first else "") + NEXT)

    def is_merged(self, tid="1", by="developer", commits=("Model (#1)",)):
        """One commit for the ticket, on the branch and in the state, and nothing left over."""
        ticket = self.ticket(tid)
        self.assertEqual((ticket["status"], ticket["merged"], ticket["approvedBy"]), ("merged", self.tip(), by))
        self.assertNotIn("merging", ticket)
        self.assertEqual((self.subjects(), self.changes()), (list(commits), ""))
        self.assertIn(f"| merged | {self.tip()[:7]} |", self.saved(self.runs, "s1-agents.md"))

    def not_merged(self, status, tip=None, tid="1"):
        self.assertEqual((self.ticket(tid)["status"], self.ticket(tid)["merged"]), (status, None))
        self.assertNotIn("merging", self.ticket(tid))
        self.assertEqual((self.tip(), self.changes()), (tip or self.tip("main"), ""))


class Allowed(Merging):
    @both
    def test_at_level_0_it_asks_then_squashes_on_the_developers_yes(self, way):
        self.passing()
        self.write("src/model/b.py", "b = 1\n", base=self.path(), commit=True)
        self.says(way, "merge", "s1", "1", code=3, out="", err=self.asks(unreported=True))
        self.not_merged("pass")
        out = self.says(way, "merge", "s1", "1", "--approved")
        self.assertEqual(out, self.merged())
        self.is_merged()
        self.assertEqual(self.tree(self.place()), self.tree())
        self.assertEqual((self.state()["firstMerge"], self.decisions()), (self.tip(), ""))
        self.assertIn(self.tree(), self.passed())

    @both
    def test_at_level_1_it_merges_without_asking_and_logs_that(self, way):
        self.level(1)
        self.passing()
        self.says(way, "merge", "s1", "1")
        self.is_merged(by="autonomy level")
        first = self.tip()
        self.assertIn("passed the merge checkpoint without asking: merge 1. Why: autonomy level 1 allows it\n",
                      self.decisions())
        self.passing("2", "src/form/a.py")
        self.assertEqual(self.says(way, "merge", "s1", "2"), self.merged("2", first=False))
        self.is_merged("2", by="autonomy level", commits=("Form (#2)", "Model (#1)"))
        self.assertEqual(self.state()["firstMerge"], first)

    @both
    def test_a_tree_that_already_passed_is_not_checked_again(self, way):
        self.passing()
        self.says(way, "checks", "s1", "1")
        out = self.says(way, "merge", "s1", "1", "--approved")
        self.assertEqual(out, self.merged(checks=f"checks skipped, tree {self.tree()[:7]} already passed them in this run"))

    def test_an_id_that_is_not_a_number_is_named_as_it_is(self):
        self.start([{"id": "docs/x", "title": "Pages", "touches": ["a"]}])
        self.claimed("docs/x")
        self.write("a", "a", base=self.path("docs-x"), commit=True)
        self.report("docs/x")
        self.says("jig", "merge", "s1", "docs/x", "--approved")
        self.assertEqual(self.subjects(), ["Pages (docs/x)"])

    def test_the_session_that_merges_joins_the_run(self):
        self.passing()
        self.env["JIG_SESSION_ID"] = "merger"
        self.jig_ok("merge", "s1", "1", "--approved")
        self.assertIn("merger", self.state()["sessions"])


class Refused(Merging):
    def test_a_ticket_that_has_not_passed_stays_as_it_is_at_every_level(self):
        self.passing(result="ISSUES")
        self.passing("2", "src/form/a.py", result="BLOCKED")
        before, only = self.state(), "only a PASS ticket merges"
        replan = " (or an ISSUES ticket on a re-recorded plan diagram, with --replanned)"
        unplanned = ("ticket 1 has no plan diagram re-recorded since its report, so --replanned doesn't apply: start a "
                     "fix agent\n")
        for level in (0, 1):
            self.level(level)
            for way in WAYS:
                for args, why in ((("9",), "no ticket 9 in run s1\n"), (("4",), f"ticket 4 is pending; {only}\n"),
                                  (("2",), f"ticket 2 is blocked; {only}\n"), (("1",), f"ticket 1 is issues; {only}{replan}\n"),
                                  (("1", "--replanned"), unplanned), (("2", "--replanned"), f"ticket 2 is blocked; {only}\n")):
                    with self.subTest(way, level=level, args=args):
                        self.says(way, "merge", "s1", *args, "--approved", code=1, out="", err=why)
        self.assertEqual((self.state(), self.subjects(), self.decisions()), (before, [], ""))

    @both
    def test_a_merged_ticket_does_not_merge_again(self, way):
        self.passing()
        self.says(way, "merge", "s1", "1", "--approved")
        self.says(way, "merge", "s1", "1", "--approved", code=1, out="",
                  err="ticket 1 is merged; only a PASS ticket merges\n")
        self.is_merged()

    @both
    def test_a_branch_with_nothing_new_is_refused(self, way):
        self.passing()
        git("revert", "-n", "HEAD", cwd=self.path())
        git("commit", "-qm", "take it back", cwd=self.path())
        self.says(way, "merge", "s1", "1", "--approved", code=1, out="",
                  err="claude/s1-1 has nothing to merge into claude/s1\n")
        self.not_merged("pass")

    @both
    def test_an_integration_worktree_with_changes_is_refused_and_keeps_them(self, way):
        self.passing()
        mine = self.write("mine.txt", "mine\n", base=self.place())
        self.says(way, "merge", "s1", "1", "--approved", code=1, out="",
                  err=f"the integration worktree {self.place()} has uncommitted changes; clean it before merging\n")
        self.assertEqual((self.saved(mine), self.subjects()), ("mine\n", []))
        os.remove(mine)
        self.not_merged("pass")

    def test_an_integration_worktree_on_another_branch_is_refused(self):
        self.passing()
        git("switch", "-qc", "mine", cwd=self.place())
        self.says("jig", "merge", "s1", "1", "--approved", code=1, out="",
                  err=f"the integration worktree {self.place()} is on mine, not claude/s1\n")
        self.assertEqual((self.tip("mine"), self.subjects()), (self.tip("main"), []))

    def test_a_wrong_call_gets_the_usage_and_takes_no_lock(self):
        self.start()
        usage = "usage: jig merge <run> <ticket> [--approved] [--replanned]\n"
        for args in (("s1",), ("s1", "1", "2"), ("s1", "1", "--approve")):
            self.says("jig", "merge", *args, code=2, err=usage)
        self.assertIn("no run nosuch in", self.run_it("jig", "merge", "nosuch", "1").stderr)
        self.assertEqual([name for name in os.listdir(self.runs) if name.startswith("nosuch")], [])

    @both
    def test_a_commit_hook_that_refuses_leaves_nothing_behind(self, way):
        self.passing()
        hook = self.write(".git/hooks/pre-commit", "#!/bin/sh\necho 'not today' >&2\nexit 1\n")
        os.chmod(hook, 0o755)
        r = self.run_it(way, "merge", "s1", "1", "--approved")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not today", r.stderr)
        self.not_merged("pass")
        os.remove(hook)
        self.says(way, "merge", "s1", "1")
        self.is_merged()


class Conflict(Merging):
    def test_a_conflict_needs_a_merger_and_touches_nothing_at_every_level(self):
        for level in (0, 1):
            for way in WAYS:
                with self.subTest(way, level=level):
                    self.tearDown()
                    self.setUp()
                    self.level(level)
                    self.passing(rel="shared file.txt", text="one\n")
                    self.passing("2", rel="shared file.txt", text="two\n")
                    self.says(way, "merge", "s1", "1", "--approved")
                    before = self.tip()
                    self.says(way, "merge", "s1", "2", "--approved", code=2, out="", err=(
                        f"conflict: merger needed for 2 in shared file.txt. In {self.path('2')}, merge claude/s1 into "
                        f"claude/s1-2 and resolve, then run `~/.jig/bin/jig merge s1 2` again\n"))
                    self.not_merged("conflict", before, "2")
                    self.assertIn("merger needed: 2", self.jig_ok("next", "s1"))
                    self.resolve_and_merge(way, level)

    def resolve_and_merge(self, way, level):
        git("merge", "-q", "-s", "ours", "-m", "resolve", "claude/s1", cwd=self.path("2"))
        if level == 0:
            self.says(way, "merge", "s1", "2", "--approved", code=3, out="", err=self.asks("2", changed=True))
            self.not_merged("conflict", self.tip(), "2")
        self.says(way, "merge", "s1", "2", "--approved")
        self.is_merged("2", by="autonomy level" if level else "developer", commits=("Form (#2)", "Model (#1)"))
        self.assertEqual(self.saved(self.place(), "shared file.txt"), "two\n")


class Approval(Merging):
    @both
    def test_it_is_kept_for_the_commit_it_was_given_on(self, way):
        self.passing()
        mine = self.write("mine.txt", "mine\n", base=self.place())
        self.assertEqual(self.run_it(way, "merge", "s1", "1", "--approved").returncode, 1)
        os.remove(mine)
        self.says(way, "merge", "s1", "1")
        self.is_merged()

    @both
    def test_a_branch_that_changed_is_asked_about_again_whatever_flag_comes_with_it(self, way):
        self.passing()
        os.remove(self.stopped_after_approval(way))
        self.write("src/model/b.py", "b = 1\n", base=self.path(), commit=True)
        for flags in ((), ("--approved",)):
            with self.subTest(flags):
                self.edit_state(lambda s: s["tickets"]["1"].update(approval=self.first))
                self.says(way, "merge", "s1", "1", *flags, code=3, out="", err=self.asks(changed=True))
                self.not_merged("pass")
        self.says(way, "merge", "s1", "1", "--approved")
        self.is_merged()

    def stopped_after_approval(self, way):
        mine = self.write("mine.txt", "mine\n", base=self.place())
        self.assertEqual(self.run_it(way, "merge", "s1", "1", "--approved").returncode, 1)
        self.first = self.ticket()["approval"]
        return mine

    @both
    def test_a_yes_to_what_was_shown_does_not_cover_a_commit_made_since(self, way):
        self.passing()
        self.says(way, "merge", "s1", "1", code=3, err=self.asks())
        self.write("src/model/b.py", "b = 1\n", base=self.path(), commit=True)
        self.says(way, "merge", "s1", "1", "--approved", code=3, out="", err=self.asks(changed=True))
        self.says(way, "merge", "s1", "1", code=3, out="", err=self.asks(unreported=True))
        self.says(way, "merge", "s1", "1", "--approved")
        self.is_merged()

    def test_being_asked_is_not_a_yes(self):
        self.passing()
        for _ in range(2):
            self.says("jig", "merge", "s1", "1", code=3, err=self.asks())
        self.not_merged("pass")

    def test_a_ledger_that_cannot_be_read_stops_the_merge(self):
        self.passing()
        self.write("data/grades.md", "nothing here\n")
        r = self.run_it("jig", "merge", "s1", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("has no '**Current autonomy level: N.**' line", r.stderr)
        self.not_merged("pass")


class FailedChecks(Merging):
    def failure(self, end):
        return (f"$ test ! -e broken\n(in {self.place()})\n\nchecks failed after merging 1, so the merge was undone "
                f"(full output in {self.log('integration')}). {end}\n")

    @both
    def test_the_merge_is_undone_and_counted_as_a_fix_until_the_last(self, way):
        self.passing(rel="broken")
        fix = f"Start a fix agent in {self.path()}."
        for n, (status, fixes, end) in enumerate((("issues", 1, fix), ("issues", 2, fix), ("blocked", 2, "1 is now BLOCKED."))):
            self.edit_state(lambda s: s["tickets"]["1"].update(status="pass"))
            self.says(way, "merge", "s1", "1", *([] if n else ["--approved"]), code=1, out="", err=self.failure(end))
            self.not_merged(status)
            self.assertEqual((self.ticket()["fixes"], self.ticket().get("blockedWhy")),
                             (fixes, "still ISSUES after 2 fixes" if status == "blocked" else None))
        self.assertIn("still ISSUES after 2 fixes", self.jig_ok("status", "s1", "--spec"))
        self.assertEqual(self.passed(), [self.tree(self.place())])

    @both
    def test_a_fixed_ticket_merges(self, way):
        self.passing(rel="broken")
        self.assertEqual(self.run_it(way, "merge", "s1", "1", "--approved").returncode, 1)
        git("mv", "broken", "fixed", cwd=self.path())
        git("commit", "-qm", "fix", cwd=self.path())
        self.report()
        self.says(way, "merge", "s1", "1", code=3, err=self.asks(changed=True))
        self.says(way, "merge", "s1", "1", "--approved")
        self.is_merged()

    @both
    def test_checks_that_cannot_run_undo_it_and_count_nothing(self, way):
        self.passing()
        self.use(None)
        self.says(way, "merge", "s1", "1", "--approved", code=1, out="", err=(
            "the checks couldn't run: checks.py: no `checks` in this repository's settings\n\nSo the merge was undone. "
            "Fix that, then merge again.\n"))
        self.not_merged("pass")
        self.assertEqual(self.ticket()["fixes"], 0)


class Bootstrap(Merging):
    def bootstrapping(self, setup, checks="true"):
        self.passing()
        self.edit_state(lambda s: s.update(bootstrap="1"))
        self.use(checks, worktreeSetup=setup)

    @both
    def test_its_merge_sets_the_integration_worktree_up_before_the_checks(self, way):
        self.bootstrapping('echo "$MAIN" > .git-setup; mkdir -p data; mv .git-setup data/setup-ran', "test -e data/setup-ran")
        self.says(way, "merge", "s1", "1", "--approved")
        self.assertEqual(self.saved(self.place(), "data", "setup-ran"), self.root + "\n")
        self.assertEqual(self.ticket()["status"], "merged")

    @both
    def test_a_setup_that_fails_undoes_the_merge(self, way):
        self.bootstrapping("echo no network; exit 3")
        self.says(way, "merge", "s1", "1", "--approved", code=1, out="", err=(
            f"worktreeSetup failed in {self.place()}:\nno network\n\nworktreeSetup runs in the integration worktree once "
            f"bootstrap ticket 1 merges, so the merge was undone. Fix the ticket or the setting, then merge again.\n"))
        self.not_merged("pass")

    def test_another_tickets_merge_does_not_set_it_up(self):
        self.passing()
        self.use("true", worktreeSetup="exit 3")
        self.says("jig", "merge", "s1", "1", "--approved")
        self.is_merged()


if __name__ == "__main__":
    unittest.main()
