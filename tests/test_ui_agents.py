"""`jig ui` is for the developer: it won't start inside an agent's session."""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import jig_binary  # noqa: E402

setUpModule = jig_binary.setUpModule
HOSTS = ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID")


class InASession(unittest.TestCase):
    def test_each_hosts_session_is_refused_before_anything_listens(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, ".git"))
            for variable in HOSTS:
                with self.subTest(variable=variable):
                    env = {"PATH": "/usr/bin:/bin", "HOME": tmp, "BROWSER": "true", variable: "s1"}
                    done = subprocess.run([jig_binary.BINARY, "ui"], cwd=tmp, env=env, capture_output=True, text=True,
                                          timeout=20)
                    self.assertEqual((done.returncode, done.stdout), (1, ""), done.stderr)
                    self.assertIn(variable, done.stderr)
                    self.assertIn("your own terminal", done.stderr)


if __name__ == "__main__":
    unittest.main()
