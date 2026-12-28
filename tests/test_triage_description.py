import resource
import signal
import subprocess
import unittest
from pathlib import Path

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
