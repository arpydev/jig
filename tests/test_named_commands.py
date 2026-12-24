"""Every `drive.py` or `stage.py` command the skills, docs, hooks and `jig` name is one the script accepts."""
import os
import re
import subprocess
import sys
import unittest

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = {"drive": os.path.join("skills", "implement-spec", "scripts", "drive.py"),
           "stage": os.path.join("skills", "implement", "scripts", "stage.py")}
NAMED = re.compile(r"`(?:python3 [^`\n]*?)?(drive|stage)\.py['\"]? ([a-z]+)")
PLACES = ("skills", "docs", "hooks", "src", "agents", ".claude/skills", "README.md", "AGENTS.md", "CLAUDE.md")


def accepted(script):
    """The commands the script's own parser takes, from the choices its usage error lists."""
    r = subprocess.run([sys.executable, os.path.join(CORE, script), "no-such-command", "x"], capture_output=True,
                       text=True, cwd=CORE)
    listed, = re.findall(r"invalid choice: 'no-such-command' \(choose from ([^)]*)\)", r.stderr)
    return set(re.findall(r"[a-z]+", listed))


class NamedCommands(unittest.TestCase):
    def test_every_command_named_is_one_the_script_accepts(self):
        known = {name: accepted(script) for name, script in SCRIPTS.items()}
        files = subprocess.run(["git", "ls-files", "-z", *PLACES], cwd=CORE, capture_output=True, text=True,
                               check=True).stdout.split("\0")
        unknown, seen = [], 0
        for path in filter(None, files):
            if "/upstream/" in path:
                continue
            with open(os.path.join(CORE, path), encoding="utf-8", errors="ignore") as f:
                for name, command in NAMED.findall(f.read()):
                    seen += 1
                    if command not in known[name]:
                        unknown.append(f"{path}: {name}.py {command}")
        self.assertGreater(seen, 10)
        self.assertEqual(unknown, [])


if __name__ == "__main__":
    unittest.main()
