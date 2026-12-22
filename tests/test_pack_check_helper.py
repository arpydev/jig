"""Tests for pack_check.py, the Python side of a pack check: the helper, the walkthrough in docs/pack-checks.md
and the overrides report, each run through `jig check`."""
import json
import os
import re
import shutil
import sys
import textwrap
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_pack_checks import CORE, FAIL, HELPER, NEEDS_DEVELOPER, PASS, Project, setUpModule, write  # noqa: E402, F401

OVERRIDES = os.path.join(CORE, "skills", "retro", "scripts", "overrides.py")


class Helper(Project):
    """pack_check.py: what an author's function can do without breaking the contract."""

    def answer(self, body):
        pack = self.copy_pack("python")
        write(os.path.join(pack, "checks", "migrations.py"),
              f"import sys\nimport pack_check\n\n\ndef check(request):\n    {body}\n\n\nsys.exit(pack_check.answer(check))\n")
        self.install(pack)
        self.enable("migrations")
        done = self.jig("migrations")
        shutil.rmtree(pack)
        return done

    def test_a_print_in_the_check_is_a_diagnostic_and_not_part_of_the_answer(self):
        done = self.answer("print('looking'); return pack_check.passed(request.check)")
        self.assertEqual((done.returncode, done.stdout), (PASS, "migrations: pass: migrations\nDiagnostics:\nlooking\n"))

    def test_what_a_program_it_runs_prints_is_a_diagnostic_and_not_part_of_the_answer(self):
        done = self.answer("import subprocess; print('before'); subprocess.run(['echo', 'from a program'], check=True); "
                           "return pack_check.passed('ran it')")
        self.assertEqual((done.returncode, done.stdout),
                         (PASS, "migrations: pass: ran it\nDiagnostics:\nbefore\nfrom a program\n"))

    def test_text_is_made_one_line(self):
        done = self.answer("return pack_check.failed('a\\n b', 'c\\td\\x1b[0m')")
        self.assertEqual((done.returncode, done.stderr), (FAIL, "migrations: fail: a b\n- c d [0m\n"))

    def test_an_error_or_a_missing_answer_is_not_a_pass(self):
        self.assert_no_answer(self.answer("raise ValueError('boom')"), "exited with code 1", "ValueError: boom")
        self.assert_no_answer(self.answer("return None"), "exited with code 1", "check returned None")


class Walkthrough(Project):
    """docs/pack-checks.md, followed step by step."""

    def test_the_check_it_builds_gives_each_result(self):
        with open(os.path.join(CORE, "docs", "pack-checks.md"), encoding="utf-8") as f:
            steps = f.read().split("## The contract")[0]
        blocks = [(kind, textwrap.dedent(body)) for kind, body in
                  re.findall(r"^ *```(\w+)\n(.*?)^ *```$", steps, re.S | re.M)]
        self.assertEqual([kind for kind, _ in blocks], ["python", "json", "json", "text"])
        script, pack_json, settings, output = (body for _, body in blocks)
        pack = os.path.join(self.tmp, "walkthrough")
        write(os.path.join(pack, "checks", "changelog.py"), script)
        shutil.copy(HELPER, os.path.join(pack, "checks"))
        write(os.path.join(pack, "pack.json"), pack_json)
        write(os.path.join(self.repo, ".claude", "workflow.json"), settings)
        self.install(pack)
        done = self.jig("changelog")
        self.assertEqual((done.returncode, done.stderr), (FAIL, output))
        write(os.path.join(self.repo, "CHANGELOG.md"), "Fixes a typo\n")
        self.assertEqual(self.jig("changelog").returncode, PASS)
        write(os.path.join(self.repo, "CHANGELOG.md"), "BREAKING: drops a flag\n")
        self.assertEqual(self.jig("changelog").returncode, NEEDS_DEVELOPER)


class OverridesReport(Project):
    """The shipped analysis task, run through the same interface."""

    def setUp(self):
        super().setUp()
        self.install(self.make_pack({"overrides": {"command": ["python3", "-I", OVERRIDES, "report", "--check"]}}))
        self.enable("overrides")

    def write_log(self, *uses):
        write(self.log, "".join(json.dumps({"guard": g, "rule": r, "date": d, "reason": "wrong\there"}) + "\n"
                                for g, r, d in uses))

    def test_no_log_passes(self):
        self.assertEqual(self.jig("overrides").stdout, "overrides: pass: No guard rule to change or cut\n")

    def test_a_rule_overridden_three_times_needs_the_developer(self):
        self.write_log(*[("git-guard", "force-push", "2026-12-01")] * 3, ("zsh-guard", "glob", "2026-12-02"))
        done = self.jig("overrides")
        self.assertEqual(done.returncode, NEEDS_DEVELOPER)
        self.assertEqual(done.stderr, "overrides: needs developer: 1 guard rule to change or cut\n"
                         "- git-guard: force-push: 3 use(s), last 2026-12-01 CHANGE OR CUT. Reasons: wrong here\n")

    def test_a_log_it_cannot_read_is_not_a_pass(self):
        write(self.log, "{not json\n")
        self.assert_no_answer(self.jig("overrides"), "exited with code 1")

    def test_since_applies_to_the_check(self):
        self.install(self.make_pack({"overrides": {
            "command": ["python3", "-I", OVERRIDES, "report", "--check", "--since", "2026-12-05"]}}))
        self.write_log(*[("git-guard", "force-push", "2026-12-01")] * 3)
        self.assertEqual(self.jig("overrides").returncode, PASS)


if __name__ == "__main__":
    unittest.main()
