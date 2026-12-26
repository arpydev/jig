"""The install tests must leave a developer's own `jig` binary alone, in ~/.jig/bin or in JIG_BIN_DIR."""
import hashlib
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD_HOMES = {name: os.environ.get(name) or os.path.expanduser(home)
               for name, home in (("CARGO_HOME", "~/.cargo"), ("RUSTUP_HOME", "~/.rustup"))}
SESSION_TESTS = ["test_drive.DriveTest.test_brief_names_the_next_pending_step_for_a_fresh_session",
                 "test_stage.StartTest.test_needs_a_session_id"]
UNINSTALLS = ["test_setup_workflow.UninstallTest.test_removes_core_and_pack_links_and_keeps_your_own",
              "test_install.Lifecycle.test_uninstall_keeps_unrelated_settings"]


class DevelopersBinary(unittest.TestCase):
    def survives(self, test, custom):
        with tempfile.TemporaryDirectory() as home:
            folder = os.path.join(home, *(["tools"] if custom else [".jig", "bin"]))
            os.makedirs(folder)
            content = b"the developer's binary"
            with open(os.path.join(folder, "jig"), "wb") as f:
                f.write(content)
            with open(os.path.join(folder, "jig.sha256"), "w") as f:
                f.write(f"{hashlib.sha256(content).hexdigest()}  jig-v1.0.0-linux-x86_64\n")
            ran = subprocess.run([sys.executable, "-m", "unittest", test], cwd=HERE, capture_output=True, text=True,
                                 stdin=subprocess.DEVNULL,
                                 env=dict(os.environ, **BUILD_HOMES, HOME=home, JIG_BIN_DIR=folder if custom else ""))
            self.assertEqual(ran.returncode, 0, ran.stderr)
            self.assertTrue(os.path.exists(os.path.join(folder, "jig")), f"{test} removed it")

    def test_it_survives_the_install_tests(self):
        for test in UNINSTALLS:
            for custom in (False, True):
                with self.subTest(test=test, custom=custom):
                    self.survives(test, custom)


class DevelopersSession(unittest.TestCase):
    def test_the_driver_and_stage_tests_do_not_join_it(self):
        for test in SESSION_TESTS:
            with self.subTest(test=test), tempfile.TemporaryDirectory() as home:
                ran = subprocess.run([sys.executable, "-m", "unittest", test], cwd=HERE, text=True,
                                     capture_output=True, stdin=subprocess.DEVNULL,
                                     env=dict(os.environ, **BUILD_HOMES, HOME=home, CLAUDE_HOME=home,
                                              JIG_SESSION_ID="developers", CLAUDE_CODE_SESSION_ID="developers"))
                self.assertEqual(ran.returncode, 0, ran.stderr)
                self.assertFalse(os.path.exists(os.path.join(home, "run-sessions")), f"{test} joined it")


if __name__ == "__main__":
    unittest.main()
