"""Every writer of a session's marker waits for the one lock beside it, <marker>.lock."""
import fcntl
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS = os.path.join(CORE, "hooks")
DRIVE = os.path.join(CORE, "skills", "implement-spec", "scripts")
TYPED = {"session_id": "s1", "hook_event_name": "UserPromptSubmit", "prompt": "override git-guard why"}


def python(folder, code):
    return [sys.executable, "-c", f"import sys; sys.path.insert(0, {folder!r}); {code}"]


setUpModule = jig_binary.setUpModule
WRITERS = {
    "a typed override, written by jig": ([jig_binary.BINARY, "guard", "run"], TYPED),
    "a spent override": (python(HOOKS, "import override; override.lifted({'session_id': 's1'}, 'docs-guard', 'r')"),
                         None),
    "joining a run": (python(DRIVE, "import drive; drive.mark_session('s1', 'state.json')"), None),
}


class MarkerLock(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        self.marker = os.path.join(self.home, "run-sessions", "s1.json")
        os.makedirs(os.path.dirname(self.marker))
        with open(self.marker, "w") as f:
            json.dump({"overrides": [{"guard": "docs-guard", "reason": ""}]}, f)
        self.env = dict(os.environ, CLAUDE_HOME=self.home, HOME=self.home,
                        JIG_OVERRIDES_LOG=os.path.join(self.home, "overrides.jsonl"))

    def read(self):
        with open(self.marker) as f:
            return f.read()

    def test_no_writer_changes_the_marker_while_another_holds_its_lock(self):
        for name, (argv, event) in WRITERS.items():
            with self.subTest(name):
                before = self.read()
                with open(self.marker + ".lock", "w") as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX)
                    writer = subprocess.Popen(argv, env=self.env, cwd=self.home, stdin=subprocess.PIPE, text=True)
                    writer.stdin.write(json.dumps(event) if event else "")
                    writer.stdin.close()
                    with self.assertRaises(subprocess.TimeoutExpired):
                        writer.wait(timeout=1)
                    self.assertEqual(self.read(), before)
                self.assertEqual(writer.wait(timeout=10), 0)
                self.assertNotEqual(self.read(), before)


if __name__ == "__main__":
    unittest.main()
