"""The guide's terminal steps, run as written on a clean account: install, check the guards, then start a run."""
import json
import os
import re
import subprocess
import tempfile
import unittest

import jig_binary
from test_guide import CORE, guide_text

setUpModule = jig_binary.setUpModule
HOST_VARS = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "JIG_SESSION_ID", "CODEX_THREAD_ID", "CLAUDE_HOME", "JIG_BIN_DIR")


class CleanAccount(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = os.path.realpath(tmp.name)
        self.repo = os.path.join(self.top, "my shop")
        self.env = {k: v for k, v in os.environ.items() if k not in HOST_VARS}
        self.env["HOME"] = self.top
        os.makedirs(os.path.join(self.repo, ".jig"))
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        with open(os.path.join(self.repo, ".jig", "workflow.json"), "w") as f:
            json.dump({"version": 1, "committed": True, "tracker": {"kind": "github"}, "checks": "true",
                       "docs": {"glossary": "GLOSSARY.md", "adr": "docs/adr"}, "runData": "~/.jig/runs/shop",
                       "verifySkill": "verify-shop"}, f)

    def sh(self, command, cwd=None):
        r = subprocess.run(["bash", "-ec", command], cwd=cwd or self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, f"{command}\n{r.stdout}{r.stderr}")
        return r.stdout

    def test_the_terminal_steps_install_check_and_start_a_run(self):
        body = guide_text().split("### Run from a terminal\n", 1)[1].split("\n### ", 1)[0]
        steps = re.search(r"```bash\n(.*?)```", body, re.S).group(1).replace("<ticket>", "7")
        for home in (None, os.path.join(self.top, "claude home")):
            with self.subTest(home=home):
                if home:
                    self.env["CLAUDE_HOME"] = home
                    steps = steps.replace("~/.claude", '"$CLAUDE_HOME"').replace("start 7", "start 8")
                self.sh("./install.sh --owner no && python3 scripts/doctor.py", cwd=CORE)
                self.sh("mkdir -p ~/.jig/bin && cp target/debug/jig ~/.jig/bin/jig", cwd=CORE)
                out = self.sh(steps)
                self.assertRegex(out, r"(?s)\Aok\n.*[78]: grill phase")
                folder = os.path.join(home or os.path.join(self.top, ".claude"), "run-sessions")
                markers = [name for name in os.listdir(folder) if name.endswith(".json")]
                self.assertEqual(len(markers), 1)
                with open(os.path.join(self.top, ".jig", "runs", "shop", "runs", f"{8 if home else 7}-implement.json")) as f:
                    self.assertEqual([s + ".json" for s in json.load(f)["sessions"]], markers)


if __name__ == "__main__":
    unittest.main()
