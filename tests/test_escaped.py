"""ledger.py escaped: defects found after a run was called ready."""
import json
import os
import re
import unittest

from test_grade_run import CLEAN, SETTINGS, LedgerBase

FAKE_GH_ESCAPED = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_GH"]) as f:
    data = json.load(f)
with open(os.environ["FAKE_GH"] + ".cwd", "w") as f:
    f.write(os.getcwd())
key = " ".join(sys.argv[1:])
if key not in data:
    sys.stderr.write("fake gh: no canned answer for " + key + "\\n")
    sys.exit(1)
print(json.dumps(data[key]))
"""
JIRA = dict(SETTINGS, tracker={"kind": "jira", "project": "X", "tickets": "jira"})


class EscapedTest(LedgerBase):
    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.root, "bin")
        os.makedirs(self.bin)
        gh = os.path.join(self.bin, "gh")
        with open(gh, "w") as f:
            f.write(FAKE_GH_ESCAPED)
        os.chmod(gh, 0o755)
        self.canned = os.path.join(self.root, "gh.json")
        self.gh = {}
        self.env = dict(self.env, PATH=self.bin + os.pathsep + os.environ["PATH"], FAKE_GH=self.canned)
        with open(self.report, "w") as f:
            f.write(CLEAN)

    def save_canned(self):
        with open(self.canned, "w") as f:
            json.dump(self.gh, f)

    def canned_pr(self, ticket, pr, state="MERGED", comments=(), inline=(), bugs=(), earlier=None, later_bugs=()):
        g = self.gh
        closing = ([{"number": earlier}] if earlier else []) + [{"number": pr, "url": f"https://x/pull/{pr}"}]
        g[f"issue view {ticket} --json closedByPullRequestsReferences"] = {"closedByPullRequestsReferences": closing}
        if earlier:
            g[f"pr view {earlier} --json number,url,state,mergedAt,comments,reviews"] = {
                "number": earlier, "url": f"https://x/pull/{earlier}", "state": "CLOSED", "mergedAt": None,
                "comments": [], "reviews": []}
        g[f"pr view {pr} --json number,url,state,mergedAt,comments,reviews"] = {
            "number": pr, "url": f"https://x/pull/{pr}", "state": state, "mergedAt": "2026-12-01T00:00:00Z",
            "comments": [{"author": {"login": a, "is_bot": b}, "body": body, "url": f"https://x/c/{i}"}
                         for i, (a, b, body) in enumerate(comments)], "reviews": []}
        g[f"api --paginate --slurp repos/{{owner}}/{{repo}}/pulls/{pr}/comments"] = [[
            {"user": {"login": a, "type": "Bot" if b else "User"}, "body": body, "html_url": f"https://x/i/{i}"}
            for i, (a, b, body) in enumerate(inline)]]
        def cross(found):
            return [{"event": "cross-referenced", "source": {"issue": {
                "number": n, "title": t, "html_url": f"https://x/{n}", "created_at": when}}} for n, t, when in found]
        g[f"api --paginate --slurp repos/{{owner}}/{{repo}}/issues/{ticket}/timeline"] = [cross(bugs), cross(later_bugs)]
        self.save_canned()

    def add_runs(self, names):
        for i, name in enumerate(names):
            r = self.add(run_name=name, agent=f"g{i}")
            self.assertEqual(r.returncode, 0, r.stderr)

    def row(self, run_name):
        with open(self.ledger) as f:
            return next(line for line in f if line.startswith(f"| 2026-11-24 | {run_name} |"))

    def settings_jira(self):
        with open(os.path.join(self.root, ".claude", "workflow.json"), "w") as f:
            json.dump(JIRA, f)

    def test_list_shows_last_five_with_pr_comments_and_bugs_after_the_merge(self):
        self.add_runs([str(10 + i) for i in range(6)])
        self.canned_pr(15, 40, comments=[("ann", False, "Wrong rounding\nmore"), ("ci", True, "Coverage 80%"),
                                         ("bot", True, "Bug: null deref\nx"), ("vercel", False, "[vc]: #abc"),
                                         ("ci[bot]", False, "Deployed")],
                       inline=[("bob", False, "Typo here")],
                       bugs=[(77, "Crash after release", "2026-12-05T00:00:00Z"), (60, "Old thing", "2026-11-01T00:00:00Z")])
        for n in (11, 12, 13, 14):
            self.canned_pr(n, 30 + n)
        r = self.ledger_cmd("escaped")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        self.assertNotIn("run 10", out)
        self.assertEqual(len(re.findall(r"^run 1\d:", out, re.M)), 5)
        for want in ("https://x/pull/40", "MERGED", "ann: Wrong rounding", "https://x/c/0", "bot: Bug: null deref",
                     "bob: Typo here", "#77 Crash after release", "https://x/77"):
            self.assertIn(want, out)
        for dropped in ("Coverage 80%", "Old thing", "more", "vercel", "[vc]", "Deployed"):
            self.assertNotIn(dropped, out)

    def test_non_github_tracker_says_check_by_hand(self):
        self.add_runs(["11"])
        self.settings_jira()
        r = self.ledger_cmd("escaped")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("check by hand", r.stdout)

    def test_medium_zeroes_c1_regrades_and_notes_old_values(self):
        self.add_runs(["10", "11"])
        self.canned_pr(11, 41)
        r = self.ledger_cmd("escaped", "11", "medium", "--ref", "#77")
        self.assertEqual(r.returncode, 0, r.stderr)
        row = self.row("11")
        self.assertIn("| 0 | 3 | 3 | 3 | 3 | 3 | 3 | 2.57 | C |", row)
        self.assertIn("medium (#77)", row)
        self.assertIn("C1 3->0, mean 3.00->2.57, B->C: escaped medium", row)

    def test_low_leaves_scores_and_other_rows_are_untouched(self):
        self.add_runs(["10", "11"])
        before = self.row("10")
        self.canned_pr(11, 41)
        r = self.ledger_cmd("escaped", "11", "low", "--ref", "#78")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("| 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3.00 | B |", self.row("11"))
        self.assertIn("low (#78)", self.row("11"))
        self.assertEqual(self.row("10"), before)

    def test_second_defect_appends_and_c1_drops_once(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41)
        self.ledger_cmd("escaped", "11", "medium", "--ref", "#77")
        r = self.ledger_cmd("escaped", "11", "high", "--ref", "#79")
        self.assertEqual(r.returncode, 0, r.stderr)
        row = self.row("11")
        self.assertIn("medium (#77); high (#79)", row)
        self.assertEqual(row.count("C1 "), 1)
        self.assertIn("| 0 | 3 | 3 | 3 | 3 | 3 | 3 | 2.57 | C |", row)

    def test_high_warns_and_leaves_the_level(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41)
        r = self.ledger_cmd("escaped", "11", "high", "--ref", "#79")
        self.assertIn("drops one level, confirm with the developer", r.stdout)
        with open(self.ledger) as f:
            self.assertIn("**Current autonomy level: 0.**", f.read())

    def test_grader_missed_adds_a_note(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41)
        self.ledger_cmd("escaped", "11", "low", "--ref", "#78", "--grader-missed")
        self.assertIn("grader missed", self.row("11"))

    def test_none_marks_the_run_final(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41)
        r = self.ledger_cmd("escaped", "11", "none")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("| none |", self.row("11"))

    def test_refuses_unmerged_unknown_run_and_missing_ref(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41, state="OPEN")
        before = self.ledger_text()
        for args, word in ((("11", "medium", "--ref", "#1"), "#41"), (("99", "low", "--ref", "#1"), "99"),
                           (("11", "low"), "--ref"), (("11", "none"), "#41")):
            with self.subTest(args=args):
                r = self.ledger_cmd("escaped", *args)
                self.assertEqual(r.returncode, 1)
                self.assertIn(word, r.stderr)
        self.assertEqual(self.ledger_text(), before)

    def test_non_github_tracker_records_and_asks_to_confirm_the_merge(self):
        self.add_runs(["11"])
        self.settings_jira()
        r = self.ledger_cmd("escaped", "11", "low", "--ref", "PROJ-9")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("merge not checked: confirm the PR has merged", r.stdout)
        self.assertIn("low (PROJ-9)", self.row("11"))

    def test_ticket_is_the_last_number_in_the_run_name(self):
        self.add_runs(["62-64-63"])
        self.canned_pr(63, 50)
        self.assertEqual(self.ledger_cmd("escaped", "62-64-63", "none").returncode, 0)

    def ledger_text(self):
        with open(self.ledger) as f:
            return f.read()

    def test_level_change_rows_are_not_runs(self):
        self.add_runs(["11"])
        level_row = "| 2026-12-01 | 0 | 1 | calibration done |\n"
        text = self.ledger_text().replace("## Level changes\n", "## Level changes\n" + level_row, 1)
        with open(self.ledger, "w") as f:
            f.write(text)
        self.canned_pr(11, 41)
        r = self.ledger_cmd("escaped")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(re.findall(r"^run ", r.stdout, re.M)), 1, r.stdout)
        self.assertEqual(self.ledger_cmd("escaped", "0", "low", "--ref", "#1").returncode, 1)

    def test_gh_runs_in_the_repo_given(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41)
        self.ledger_cmd("escaped")
        with open(self.canned + ".cwd") as f:
            self.assertEqual(f.read(), self.root)

    def test_gh_failure_is_reported_not_taken_for_no_pr(self):
        self.add_runs(["11"])
        listed = self.ledger_cmd("escaped")
        self.assertIn("gh issue failed", listed.stdout)
        self.assertNotIn("no PR found", listed.stdout)
        before = self.ledger_text()
        r = self.ledger_cmd("escaped", "11", "low", "--ref", "#1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("gh issue failed", r.stderr)
        self.assertEqual(self.ledger_text(), before)

    def test_merged_pr_wins_over_an_earlier_closed_one(self):
        self.add_runs(["11"])
        self.canned_pr(11, 45, earlier=40)
        r = self.ledger_cmd("escaped", "11", "low", "--ref", "#1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("https://x/pull/45 MERGED", self.ledger_cmd("escaped").stdout)

    def test_run_names_without_a_ticket_number_are_checked_by_hand(self):
        self.add_runs(["auth-v2", "1.4.0"])
        listed = self.ledger_cmd("escaped")
        self.assertEqual(listed.stdout.count("check by hand"), 2)
        r = self.ledger_cmd("escaped", "auth-v2", "low", "--ref", "#1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("merge not checked", r.stdout)

    def test_bugs_on_a_later_timeline_page_are_listed(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41, later_bugs=[(88, "Late crash", "2026-12-09T00:00:00Z")])
        self.assertIn("#88 Late crash", self.ledger_cmd("escaped").stdout)

    def test_recording_the_same_defect_twice_changes_nothing_more(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41)
        self.ledger_cmd("escaped", "11", "low", "--ref", "#78", "--grader-missed")
        once = self.ledger_text()
        self.ledger_cmd("escaped", "11", "low", "--ref", "#78", "--grader-missed")
        self.assertEqual(self.ledger_text(), once)

    def test_a_ref_that_names_a_severity_does_not_block_the_regrade(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41)
        self.ledger_cmd("escaped", "11", "low", "--ref", "https://x/issues/high-cpu")
        self.ledger_cmd("escaped", "11", "medium", "--ref", "#77")
        self.assertIn("| 0 | 3 | 3 | 3 | 3 | 3 | 3 | 2.57 | C |", self.row("11"))

    def unlinked_pr(self, state):
        self.canned_pr(11, 41, state=state)
        self.gh["issue view 11 --json closedByPullRequestsReferences"] = {"closedByPullRequestsReferences": []}
        self.save_canned()

    def test_pr_records_a_ticket_that_no_pr_closed(self):
        self.add_runs(["11"])
        self.unlinked_pr("MERGED")
        refused = self.ledger_cmd("escaped", "11", "low", "--ref", "#77")
        self.assertEqual(refused.returncode, 1)
        self.assertIn("--pr", refused.stderr)
        r = self.ledger_cmd("escaped", "11", "low", "--ref", "#77", "--pr", "41")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("low (#77)", self.row("11"))

    def test_a_pr_given_by_number_is_refused_until_it_merges(self):
        self.add_runs(["11", "auth-v2"])
        for state in ("OPEN", "CLOSED"):
            self.unlinked_pr(state)
            before = self.ledger_text()
            for run_name in ("11", "auth-v2"):
                with self.subTest(state=state, run=run_name):
                    r = self.ledger_cmd("escaped", run_name, "none", "--pr", "41")
                    self.assertEqual(r.returncode, 1)
                    self.assertIn(f"PR #41 is {state}, not merged", r.stderr)
                    self.assertEqual(self.ledger_text(), before)

    def test_pr_without_a_run_is_refused(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41)
        r = self.ledger_cmd("escaped", "--pr", "41")
        self.assertEqual(r.returncode, 1)
        self.assertIn("--pr", r.stderr)

    def test_none_refuses_a_ref_or_grader_missed(self):
        self.add_runs(["11"])
        self.canned_pr(11, 41)
        for extra in (("--ref", "#1"), ("--grader-missed",)):
            with self.subTest(extra=extra):
                r = self.ledger_cmd("escaped", "11", "none", *extra)
                self.assertEqual(r.returncode, 1)
                self.assertIn("none takes no", r.stderr)


if __name__ == "__main__":
    unittest.main()
