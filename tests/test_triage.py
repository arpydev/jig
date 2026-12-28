"""Tests for `jig triage`: no finding of a saved review is dropped, and one that breaks an acceptance criterion is
left only with a reason, which goes in the pull request body. A missing review needs the developer's typed words. Drives the built `jig` and the real prompt hook."""
import json
import os
import resource
import signal
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from typed_rows import type_into  # noqa: E402
import jig_binary  # noqa: E402
from test_hooks import bash, isolate_pack_denylist  # noqa: E402
from test_stage import GOOD_HANDOFF, StageBase  # noqa: E402
from ticket_project import Tickets  # noqa: E402

CORE, setUpModule = jig_binary.CORE, jig_binary.setUpModule
HOOKS = os.path.join(CORE, "hooks")

SPEC = "S1 [criterion 2] A dropped finding passes."
CORRECT = "C1 [none] The log isn't rotated."


def review(spec=SPEC, correct=CORRECT, prose="## What I ran", bare=()):
    """A saved review; a report named in `bare` has no findings block."""
    parts = ["## Standards\n\n- A long name."]
    for name, above, under in (("Spec", "Missing or partial:", spec), ("Correctness", prose, correct)):
        block = under if name in bare else f"### Findings\n\n{under}"
        parts.append(f"## {name}\n\n{above}\n\n{block}")
    return "\n\n".join(parts) + "\n"


def triage(*rows):
    lines = "".join(f"| {finding} | {outcome} | {why[0] if why else 'why'} |\n" for finding, outcome, *why in rows)
    return "| Finding | Outcome | Why |\n|---|---|---|\n" + lines


FIXED = triage(("S1", "fixed"), ("C1", "fixed"))


class Briefs(unittest.TestCase):
    """Criterion 1."""

    def test_the_spec_and_correctness_briefs_ask_for_a_number_and_a_criterion(self):
        with open(os.path.join(CORE, "skills", "review-change", "SKILL.md")) as f:
            text = f.read()
        briefs = {"S1": text.split("**Spec sub-agent prompt**")[1].split("**Correctness sub-agent prompt**")[0],
                  "C1": text.split("**Correctness sub-agent prompt**")[1].split("### 5.")[0]}
        for first, brief in briefs.items():
            with self.subTest(first):
                for asked in ("`### Findings`", f"`{first} [criterion 2]`", f"`{first} [none]`", "numbered from 1", '"No findings"'):
                    self.assertIn(asked, brief)


class Triaged(StageBase):
    def setUp(self):
        super().setUp()
        self.begin()
        os.remove(os.path.join(self.runs, "7-review.md"))
        self.ok("stay", "7")
        self.ok("advance", "7", "review")

    def put(self, name, text):
        with open(os.path.join(self.runs, f"7-{name}.md"), "w") as f:
            f.write(text)

    def saved(self, rows=FIXED, **reports):
        self.put("review", review(**reports))
        self.put("triage", rows)

    def run_triage(self, session="s1"):
        command = jig_binary.as_session(["triage", "7"], session)
        return subprocess.run(command, cwd=self.root, env=self.env, capture_output=True, text=True)

    def passes(self, **options):
        r = self.run_triage(**options)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def fails(self, *says, **options):
        r = self.run_triage(**options)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        for said in says:
            self.assertIn(said, r.stderr)
        return r.stderr

    def types(self, prompt, session="s1"):
        event = {"hook_event_name": "UserPromptSubmit", "session_id": session, "cwd": self.root, "prompt": prompt}
        type_into(*jig_binary.guard(HOOKS, "run-guard", self.env), event, self.env["CLAUDE_HOME"])

    def logged(self):
        path = self.env["JIG_OVERRIDES_LOG"]
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return [(entry["guard"], entry["reason"]) for entry in map(json.loads, f)]


class Findings(Triaged):
    """Criterion 2."""

    def test_every_finding_with_a_row_passes(self):
        self.saved()
        self.assertIn("2 findings", self.passes())

    def test_a_dropped_finding_is_named(self):
        self.saved(rows=triage(("S1", "fixed")))
        self.assertNotIn("S1", self.fails("C1 has no row"))

    def test_a_repeated_row_and_a_gap_in_the_numbers_fail(self):
        self.saved(rows=triage(("S1", "fixed"), ("C1", "fixed"), ("C1", "fixed"), ("C3", "fixed")),
                   correct=CORRECT + "\nC3 [none] Another.")
        self.fails("C1 has 2 rows", "no C2")

    def test_two_findings_with_one_number_fail(self):
        self.saved(correct=CORRECT + "\n**C1 [criterion 3]** Another.")
        self.fails("two findings are numbered C1")

    def unreadable(self, line, correct=CORRECT):
        self.saved(correct=f"{correct}\n{line}")
        self.assertNotIn("override no-review", self.fails(f"can't be read: {line.strip()}", "write its report again"))

    def test_a_finding_that_names_no_criterion_fails(self):
        self.unreadable("- C2: The log isn't rotated.")

    def test_a_missing_review_fails(self):
        self.fails("no saved review")

    def test_an_unnumbered_report_fails(self):
        self.saved(spec="The dropped finding passes.", bare=("Spec",))
        self.fails('the Spec report has neither numbered findings nor "No findings"', "override no-review <reason>")

    def test_a_line_in_the_findings_block_that_is_no_finding_is_not_dropped(self):
        for line in ("C2 (criterion 2) drops.", "C2, C3 [criterion 1] both.", "| C2 | [criterion 2] | drops |",
                     "c2 [none] drops.", "Finding C2 [none] drops.", "C-2 [none] drops.", "- [none] C2 drops.",
                     "- **Lock** (criterion 2): breaks.", "C2 [AC2] drops.", "S2 [criterion 2] wrong report.",
                     "C1 and C2 are ours.", "No findings on docs.", "No findings", "## Spec notes",
                     "  C2 [criterion 2] indented under C1."):
            with self.subTest(line):
                self.unreadable(line)

    def test_prose_above_the_findings_block_blocks_nothing(self):
        prose = "C1 and C2 are ours.\n- `C1`: goes red (ran)\n| C1 | ran |\nS3 buckets are fine.\nNo findings on docs."
        self.saved(prose=prose)
        self.passes()

    def test_a_workers_verdict_line_may_end_the_block(self):
        self.saved(correct=f"{CORRECT}\n\nISSUES")
        self.passes()
        self.saved(correct=f"{CORRECT}\nISSUES\nC2 [none] after it.")
        self.fails("can't be read: ISSUES")

    def test_a_repeated_report_heading_fails(self):
        for heading in ("Spec", "Correctness"):
            with self.subTest(heading):
                self.put("review", review() + f"\n## {heading}\n\nS1 [none] A second round.\n")
                self.put("triage", FIXED)
                self.assertNotIn("override no-review", self.fails(f"2 `## {heading}` headings"))

    def test_a_row_that_says_neither_fixed_nor_left_fails(self):
        for row in ("| C1 | | |", "| C1", "| C1 | not looked at yet |"):
            with self.subTest(row):
                self.saved(rows=triage(("S1", "fixed")) + row + "\n")
                self.fails("C1's row says neither fixed nor left")

    def test_a_review_with_no_triage_file_fails(self):
        self.put("review", review())
        self.fails("S1 has no row", "C1 has no row")

    def test_a_huge_number_names_only_the_first_gap(self):
        self.saved(correct="C400000000 [none] x", rows=triage(("S1", "fixed"), ("C400000000", "fixed")))
        self.assertEqual(self.fails("no C1").count("without gaps"), 1)

    def test_no_findings_outside_the_block_is_no_answer(self):
        self.saved(spec="No findings", bare=("Spec",))
        self.fails('the Spec report has neither numbered findings nor "No findings"')

    def test_a_review_without_either_heading_fails(self):
        for heading in ("Spec", "Correctness"):
            with self.subTest(heading):
                text = review(spec="No findings", correct="No findings")
                self.put("review", text.replace(f"## {heading}\n", f"## {heading} review\n"))
                self.fails(f"no `## {heading}` heading")

    def test_a_triage_older_than_its_review_fails(self):
        self.saved()
        os.utime(os.path.join(self.runs, "7-triage.md"), (1_000_000, 1_000_000))
        self.fails("7-triage.md is older than the review")
        self.put("triage", FIXED)
        self.passes()

    def test_an_indented_line_numbered_off_the_format_is_not_detail(self):
        for line in ("  C2 (criterion 2) drops.", "  - C2: breaks criterion 2", "\t**C2** [AC2] drops.",
                     "  * __C2__ [criteria 1, 2] drops."):
            with self.subTest(line):
                self.unreadable(line)
        self.saved(correct=f"{CORRECT}\n  S3 is where it is stored.")
        self.passes()

    def test_no_findings_is_an_answer(self):
        self.put("review", review(spec="No findings", correct="No findings."))
        self.assertIn("0 findings", self.passes())


class LeftWithAReason(Triaged):
    """#229: a finding that breaks a criterion is left with a reason, and the pull request body says so."""

    def body(self):
        path = os.path.join(self.runs, "7-pr-body.md")
        if not os.path.exists(path):
            return None
        with open(path) as f:
            return f.read()

    def test_a_left_finding_with_a_reason_passes_with_nothing_typed(self):
        self.saved(rows=triage(("S1", "left", "it is a follow-up"), ("C1", "fixed")))
        self.assertIn("it is a follow-up", self.passes())
        self.assertEqual(self.logged(), [])

    def test_a_left_finding_with_a_criterion_and_no_reason_fails_and_one_with_none_does_not(self):
        for row in ("| S1 | left | |", "| S1 | left |", "| S1 | left", "| S1 | left | - |", "| S1 | left | \u2014 |", "| S1 | left | -- |", "| S1 | left | `-` |"):
            with self.subTest(row):
                self.saved(rows=triage(("C1", "left", "")) + row + "\n")
                said = self.fails("S1 is left", "Why column")
                self.assertNotIn("C1", said)
                self.assertNotIn("override", said)
        self.assertIsNone(self.body())

    def test_a_later_column_or_placeholder_is_not_a_reason(self):
        for why in (" | Backlog", "n/a", "<!-- follow up -->"):
            with self.subTest(why=why):
                self.saved(rows=triage(("S1", "left", why), ("C1", "fixed")))
                self.fails("Why column")

    def test_a_partial_write_preserves_the_previous_body(self):
        before = "- Existing PR notes. " + "detail " * 20 + "\n"
        self.put("pr-body", before)
        self.saved(rows=triage(("S1", "left", "later"), ("C1", "fixed")))

        def limit_file_size():
            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, (64, 64))

        command = jig_binary.as_session(["triage", "7"], "s1")
        result = subprocess.run(command, cwd=self.root, env=self.env, capture_output=True,
                                text=True, preexec_fn=limit_file_size)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("can't write", result.stderr)
        self.assertEqual(self.body(), before)
        self.passes()
        self.assertTrue(self.body().startswith(before))

    def test_a_fenced_example_survives_triage(self):
        example = "```text\n- Leaves S12 [criterion 99] An example.\n```\n"
        self.put("pr-body", example)
        self.saved()
        self.passes()
        self.assertEqual(self.body(), example)

    def test_rejected_as_wrong_still_fails_with_a_reason(self):
        self.saved(rows=triage(("S1", "wrong", "not so"), ("C1", "fixed")))
        self.fails("S1's row says neither fixed nor left")

    def test_the_body_lists_each_left_finding_once_and_drops_one_since_fixed(self):
        own = "- Adds x\n- Leaves S3 [bucket] public\n\nCloses #7\n"
        self.put("pr-body", own)
        correct = "- **C1 [criterion 3]** The log isn't rotated.\n  It grows."
        first = "- Leaves S1 [criterion 2] A dropped finding passes. Reason: later\n"
        second = "- Leaves **C1 [criterion 3]** The log isn't rotated. Reason: `a | b` is rare\n"
        self.saved(rows=triage(("S1", "left", "later"), ("C1", "left", "`a | b` is rare")), correct=correct)
        self.assertIn(first + second, self.passes())
        self.passes()
        self.assertEqual(self.body(), own + first + second)
        self.saved(rows=triage(("S1", "fixed"), ("C1", "left", "`a | b` is rare")), correct=correct)
        self.passes()
        self.assertEqual(self.body(), own + second)
        self.saved(correct=correct)
        self.passes()
        self.assertEqual(self.body(), own)

    def test_a_missing_body_is_made_only_when_there_is_a_finding_to_list(self):
        self.saved(rows=triage(("S1", "fixed"), ("C1", "left", "cosmetic")))
        self.passes()
        self.assertIsNone(self.body())
        self.saved(rows=triage(("S1", "left", "later"), ("C1", "fixed")))
        self.passes()
        self.assertEqual(self.body(), "- Leaves S1 [criterion 2] A dropped finding passes. Reason: later\n")


class WordCap(unittest.TestCase):
    """#229: the outbound guard's cap on a pull request body leaves the lines for left findings out."""

    def setUp(self):
        isolate_pack_denylist(self)

    def sent(self, body):
        return bash("outbound-guard.py", f"gh pr create -t x --body '{body}'")

    def test_a_generated_with_phrase_in_a_reason_is_not_a_footer(self):
        body = ("- Leaves C1 [criterion 3] The sample is kept. "
                "Reason: The sample was generated with a script that calls Claude.")
        self.assertEqual(self.sent(body), "ask")

    def test_lines_for_left_findings_do_not_count(self):
        words = " ".join(["word"] * 40)
        left = "\n".join(f"- Leaves **C{i} [criterion 3]** {words} Reason: later" for i in range(5))
        self.assertEqual(self.sent(f"Adds a thing.\n{left}"), "ask")
        self.assertEqual(self.sent(f"- Leaves S3 [bucket] {(words + " ") * 5}"), "deny")
        self.assertEqual(self.sent(f"- Leaves S3 [criterion absent {(words + ' ') * 5}"), "deny")


class DevelopersWords(Triaged):
    """A missing or unnumbered review still needs the developer's typed words."""

    def test_a_missing_review_passes_on_the_developers_words_alone(self):
        self.types("override no-review the reviewers were down")
        self.passes()
        self.passes()
        self.assertEqual(self.logged(), [("no-review", "the reviewers were down")])

    def test_words_for_a_missing_review_do_not_cover_a_later_one(self):
        self.types("override no-review the reviewers were down")
        self.passes()
        later = "## Spec\n\nNo findings\n\n## Correctness review\n\nC1 [criterion 2] serious.\n"
        for text in (later, ""):
            with self.subTest(text):
                self.put("review", text)
                self.fails("override no-review <reason>")

    def test_words_for_one_unnumbered_review_do_not_cover_another(self):
        self.saved(spec="The drop passes.", bare=("Spec",))
        self.types("override no-review fine")
        self.passes()
        self.saved(spec="The drop passes.", bare=("Spec",), correct="C1 [criterion 2] A new one.")
        self.fails("override no-review <reason>")

    def test_the_words_for_no_review_do_not_cover_an_unreadable_line(self):
        self.saved(spec="The drop passes.", bare=("Spec",), correct=f"{CORRECT}\nC2 (criterion 2) drops.")
        self.types("override no-review fine")
        self.assertNotIn("neither numbered", self.fails("can't be read: C2 (criterion 2) drops."))

    def test_a_background_answer_cannot_carry_the_words(self):
        r = self.stage_free("implement", "7", "--say", "ok, override no-review it failed")
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("type it in this conversation", r.stderr)
        self.assertNotIn("override leave-", r.stderr)

    def stage_free(self, *args):
        return subprocess.run(jig_binary.as_session(args, "s1"), cwd=self.root, env=self.env, capture_output=True, text=True)


class OtherAnswers(Tickets):
    def test_an_override_of_a_guard_still_reaches_the_background_stage(self):
        self.at_review()
        self.says("7", "--say", "override git-guard fine; please fix finding 1")
        self.assertIn("override git-guard fine", self.calls()[-2]["prompt"])


class Retro(Triaged):
    """Criterion 4."""

    def advance(self):
        command = jig_binary.as_session(["advance", "7", "retro", "--approved", "--no-pr", "a test"], "s1")
        return subprocess.run(command, cwd=self.root, env=self.env, capture_output=True, text=True)

    def test_a_failing_triage_keeps_the_run_at_review_until_it_passes(self):
        self.saved(rows=triage(("S1", "left", ""), ("C1", "fixed")))
        r = self.advance()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("Why column", r.stderr)
        self.assertEqual(self.state()["phase"], "review")
        self.saved(rows=triage(("S1", "left", "later"), ("C1", "fixed")))
        self.passes()
        r = self.advance()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.state()["phase"], "retro")

    def test_the_retro_waits_for_the_body_to_list_each_left_finding(self):
        self.saved(rows=triage(("S1", "left", "later"), ("C1", "fixed")))
        r = self.advance()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("7-pr-body.md", r.stderr)
        self.passes()
        self.put("pr-body", "- Adds x\n")
        r = self.advance()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(self.state()["phase"], "review")
        self.passes()
        r = self.advance()
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_retro_rejects_hidden_findings_and_triage_refuses_unclosed_markup(self):
        line = "- Leaves S1 [criterion 2] A dropped finding passes. Reason: later"
        self.saved(rows=triage(("S1", "left", "later"), ("C1", "fixed")))
        for opener in ("```text", "<!--"):
            with self.subTest(opener=opener):
                body = f"- Adds a change.\n\n{opener}\n{line}\n"
                self.put("pr-body", body)
                self.assertNotEqual(self.advance().returncode, 0)
                self.assertEqual(self.state()["phase"], "review")
                self.fails("unclosed")
                self.assertEqual(Path(self.runs, "7-pr-body.md").read_text(), body)

    def test_no_skill_asks_for_the_typed_words_to_leave_a_finding(self):
        for folder, _, names in os.walk(os.path.join(CORE, "skills")):
            for name in (n for n in names if n.endswith(".md")):
                with open(os.path.join(folder, name)) as f:
                    self.assertNotIn("override leave-", f.read(), os.path.join(folder, name))

    def test_a_reopened_run_needs_a_new_review(self):
        self.saved()
        self.write_handoff(GOOD_HANDOFF)
        earlier = os.path.join(self.runs, "7-review-before-reopen.md")
        with open(earlier, "w") as f:
            f.write("an earlier reopen's review")
        command = jig_binary.as_session(["advance", "7", "build", "--reopen"], "s1")
        r = subprocess.run(command, cwd=self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.fails("no saved review", session="s2")
        with open(earlier) as f:
            self.assertEqual(f.read(), "an earlier reopen's review")
        for name in ("review", "triage"):
            with open(os.path.join(self.runs, f"7-{name}-before-reopen-2.md")) as f:
                self.assertTrue(f.read(), name)


if __name__ == "__main__":
    unittest.main()
