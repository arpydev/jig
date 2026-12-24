"""Tests for `drive.py red` refusing a command whose failure doesn't come from the tests."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_drive  # noqa: E402

setUpModule = jig_binary.setUpModule

FORCED = ("true; exit 1", "true\nexit 2\n", "true && exit 1", "(true; exit 1)", "{ true; exit 1; }",
          "true; exit 1 # red", "echo 'a b'; exit 1;")
PIPED = ("true | grep FAIL", "cd . && true 2>&1 | grep -E 'FAIL|ERROR'", "true |& grep FAIL",
         "true | grep FAIL; exit $?", "(true | grep FAIL)")
HONEST = ("false", "false || exit 1", "echo 'a | b; exit 1'; false", 'test "$(echo a | cat)" = b', "echo a | cat; false",
          "set -o pipefail; false | cat", "set -euo pipefail\nfalse | cat", "false 2>&1",
          "false | cat; exit ${PIPESTATUS[0]}")


class RedCommand(test_drive.RunRepo):
    def setUp(self):
        super().setUp()
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.jig_ok("claim", "s1", "1")

    def recorded(self):
        return len(self.state()["tickets"]["1"].get("red", []))

    def refused(self, why, *command):
        r = self.drive("red", "s1", "1", "--", *command)
        self.assertEqual((r.returncode, r.stdout), (1, ""), command)
        self.assertIn(why, r.stderr)
        self.assertIn("Pass the test command itself", r.stderr)
        self.assertEqual(self.recorded(), 0)

    def test_a_passing_suite_with_a_forced_exit_is_refused(self):
        for text in FORCED:
            with self.subTest(text):
                self.refused("ends in `exit", "bash", "-c", text)

    def test_a_pipe_that_hides_the_suites_result_is_refused(self):
        for text in PIPED:
            with self.subTest(text):
                self.refused("without `pipefail`", "bash", "-c", text)

    def test_a_shell_behind_another_command_or_flags_is_read_too(self):
        for shell in (("env", "A=1", "bash", "-c"), ("timeout", "9", "/bin/sh", "-ec"), ("bash", "-e", "-c")):
            with self.subTest(shell):
                self.refused("ends in `exit", *shell, "true; exit 1")

    def test_a_command_whose_failure_is_the_tests_own_is_recorded(self):
        for n, text in enumerate(HONEST, 1):
            with self.subTest(text):
                self.ok("red", "s1", "1", "--", "bash", "-c", text)
                self.assertEqual(self.recorded(), n)
        self.ok("red", "s1", "1", "--", "bash", "-o", "pipefail", "-c", "false | cat")
        self.ok("red", "s1", "1", "--", sys.executable, "-c", "print('a | b'); raise SystemExit(1)")


if __name__ == "__main__":
    unittest.main()
