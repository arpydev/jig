"""Tests for scripts/check.sh and the CI workflow that runs it in parts."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHECK_SH = os.path.join(CORE, "scripts", "check.sh")
RUNNER = "python3 skills/setup-workflow/scripts/parallel_tests.py"
STUB = """#!/bin/bash
echo "@name@ $*" >> "$STUB_LOG"
if [ -n "$STUB_FAIL" ]; then case "@name@ $*" in "$STUB_FAIL"*) exit 1;; esac; fi
exit 0
"""


class CheckScript(unittest.TestCase):
    """scripts/check.sh against stub tools on a PATH of its own: which steps run, and which failures fail it."""

    def check(self, *args, cargo=True, npm=False, fail=None):
        with tempfile.TemporaryDirectory() as tmp:
            bin_, log = os.path.join(tmp, "bin"), os.path.join(tmp, "log")
            os.makedirs(bin_)
            for name in ["python3", "ruff", "shellcheck", "git"] + (["cargo"] if cargo else []) + (["npm"] if npm else []):
                with open(os.path.join(bin_, name), "w") as f:
                    f.write(STUB.replace("@name@", name))
                os.chmod(os.path.join(bin_, name), 0o755)
            for name in ("dirname", "xargs"):
                os.symlink(shutil.which(name), os.path.join(bin_, name))
            open(log, "w").close()
            env = {"PATH": bin_, "HOME": tmp, "STUB_LOG": log, "STUB_FAIL": fail or ""}
            r = subprocess.run([shutil.which("bash"), CHECK_SH, *args], env=env, capture_output=True, text=True)
            with open(log) as f:
                return r.returncode, r.stdout + r.stderr, f.read().splitlines()

    def test_with_cargo_it_runs_fmt_clippy_tests_and_the_bench_check(self):
        code, out, calls = self.check()
        self.assertEqual(code, 0, out)
        for call in (f"{RUNNER} tests", "cargo fmt --check", "cargo clippy --all-targets -- -D warnings", "cargo test -q",
                     "python3 scripts/bench.py --check"):
            self.assertIn(call, calls)

    def test_without_cargo_it_says_the_rust_checks_were_skipped_and_still_passes(self):
        code, out, calls = self.check(cargo=False)
        self.assertEqual(code, 0, out)
        self.assertIn("cargo is not installed: skipping", out)
        self.assertNotIn("python3 scripts/bench.py --check", calls)

    def test_with_npm_it_builds_the_page_before_cargo_and_tests_it(self):
        code, out, calls = self.check("rest", npm=True)
        self.assertEqual(code, 0, out)
        build = calls.index("npm --prefix ui run build --silent")
        self.assertLess(build, calls.index("cargo clippy --all-targets -- -D warnings"))
        self.assertIn("npm --prefix ui test --silent", calls)

    def test_the_page_is_built_before_the_tests_that_serve_it(self):
        code, out, calls = self.check("tests", "2/3", npm=True)
        self.assertEqual(code, 0, out)
        self.assertLess(calls.index("npm --prefix ui run build --silent"), calls.index(f"{RUNNER} tests --shard 2/3"))
        self.assertNotIn("npm --prefix ui test --silent", calls)

    def test_a_failing_page_build_or_test_fails_the_build_by_name(self):
        for step in ("ci", "run build", "test"):
            with self.subTest(step=step):
                code, out, _ = self.check("rest", npm=True, fail=f"npm --prefix ui {step}")
                self.assertEqual(code, 1, out)
                self.assertRegex(out, r"FAILED: .*\bui\b")

    def test_each_failing_step_fails_the_build_by_name(self):
        for fail, name in (("cargo fmt", "rustfmt"), ("cargo clippy", "clippy"), ("cargo test", "cargo-test"),
                           ("python3 scripts/bench.py", "bench"), (RUNNER, "tests"), ("ruff check", "ruff")):
            with self.subTest(fail=fail):
                code, out, _ = self.check(fail=fail)
                self.assertEqual(code, 1, out)
                self.assertRegex(out, rf"FAILED: .*\b{name}\b")

    def test_a_share_of_the_tests_runs_only_that_share_and_can_fail(self):
        self.assertEqual(self.check("tests", "2/3")[::2], (0, [f"{RUNNER} tests --shard 2/3"]))
        code, out, _ = self.check("tests", "2/3", fail=RUNNER)
        self.assertEqual(code, 1)
        self.assertIn("FAILED: tests", out)

    def test_the_rest_is_everything_the_full_run_does_but_the_tests(self):
        everything = self.check()[2]
        self.assertEqual(self.check("rest")[2], [c for c in everything if c != f"{RUNNER} tests"])

    def test_an_unknown_part_runs_nothing_and_fails(self):
        for args in (("test",), ("tests",), ("rest", "1/3")):
            code, out, calls = self.check(*args)
            self.assertEqual((code, calls), (2, []), args)
            self.assertIn("usage:", out)


class Workflow(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(CORE, ".github", "workflows", "checks.yml")) as f:
            self.text = f.read()

    def test_its_parts_are_the_rest_and_every_share_of_the_tests_once(self):
        listed = re.search(r"^ +part: \[(.*)\]$", self.text, re.M).group(1).split(", ")
        shares = [p for p in listed if p != "rest"]
        self.assertEqual(sorted(listed), ["rest"] + [f"tests {i}/{len(shares)}" for i in range(1, len(shares) + 1)])
        self.assertIn("run: scripts/check.sh ${{ matrix.part }}\n", self.text)

    def test_the_check_main_requires_passes_only_when_every_part_did(self):
        job = re.search(r"^  check:\n(.*?)(?=^  \S|\Z)", self.text, re.M | re.S).group(1)
        self.assertIn("needs: part\n", job)
        self.assertIn("if: always()\n", job)
        self.assertIn('test "${{ needs.part.result }}" = success', job)


if __name__ == "__main__":
    unittest.main()
