import json
import os
import resource
import signal
import subprocess
import unittest
from pathlib import Path

import fake_tracker
import jig_binary
import test_triage
from test_hooks import isolate_pack_denylist

findings, triage = test_triage.findings, test_triage.triage
setUpModule = jig_binary.setUpModule


class Description(test_triage.Triaged):
    def test_a_later_column_or_placeholder_is_not_a_reason(self):
        for why in (" | Backlog", "n/a", "<!-- follow up -->", "&nbsp;"):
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
        self.assertEqual(Path(self.runs, "7-pr-body.md").read_text(), before)
        self.passes()
        self.assertTrue(Path(self.runs, "7-pr-body.md").read_text().endswith(before))

    def test_a_fenced_example_survives_triage(self):
        example = "```text\n- Leaves S12 [criterion 99] An example. Reason: example\n```\n"
        self.put("pr-body", example)
        self.saved()
        self.passes()
        self.assertEqual(Path(self.runs, "7-pr-body.md").read_text(), example)

    def test_retro_rejects_hidden_findings_until_triage_puts_them_first(self):
        line = "- Leaves S1 [criterion 2] A dropped finding passes. Reason: later"
        self.saved(rows=triage(("S1", "left", "later"), ("C1", "fixed")))
        for opener in ("```text", "<!--"):
            with self.subTest(opener=opener):
                body = f"- Adds a change.\n\n{opener}\n{line}\n"
                self.put("pr-body", body)
                self.assertNotEqual(test_triage.Retro.advance(self).returncode, 0)
                self.assertEqual(self.state()["phase"], "review")
                self.passes()
                saved = Path(self.runs, "7-pr-body.md").read_text()
                self.assertEqual(saved, findings(line) + body)
        self.assertEqual(test_triage.Retro.advance(self).returncode, 0)


    def test_retro_reads_the_runs_pr_from_the_main_checkout(self):
        self.saved(rows=triage(("S1", "left", "A follow-up is tracked."), ("C1", "fixed")))
        self.passes()
        body = Path(self.runs, "7-pr-body.md").read_text()
        branch = subprocess.check_output(["git", "branch", "--show-current"], cwd=self.root, text=True).strip()
        state = self.state()
        state["owner"].update(branch="claude/7", worktree=str(Path(self.root, "gone")))
        Path(self.runs, "7-implement.json").write_text(json.dumps(state))
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "w"], cwd=self.root, check=True)
        test_triage.past_verify(self)
        bindir = Path(self.root, "fake-bin")
        bindir.mkdir()
        fake_tracker.install(bindir)
        tracker = Path(self.root, "tracker.json")
        fake_tracker.save(tracker, {"prs": [
            {"head": branch, "state": "OPEN", "oid": "def", "body": "- Unrelated PR."},
            {"head": "claude/7", "state": "MERGED", "oid": self.state()["proof"]["commit"], "body": body},
        ]})
        self.env.update(FAKE_TRACKER=str(tracker), PATH=str(bindir) + os.pathsep + self.env["PATH"])
        self.ok("advance", "7", "retro")
        self.assertEqual(self.state()["phase"], "retro")


class Brevity(unittest.TestCase):
    def setUp(self):
        isolate_pack_denylist(self)

    def test_a_generated_with_phrase_in_a_reason_is_not_a_footer(self):
        body = ("- Leaves C1 [criterion 3] The sample is kept. "
                "Reason: The sample was generated with a script that calls Claude.")
        self.assertEqual(test_triage.WordCap.sent(self, findings(body)), "ask")

    def test_html_footer_denied(self):
        body = "Fix.\n\n<sub>Generated with [Claude Code](https://example.test)</sub>"
        self.assertEqual(test_triage.WordCap.sent(self, body), "deny")
