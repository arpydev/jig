"""Every `drive.py`, `stage.py` or `jig` command the skills, docs, hooks, scripts and `jig` name is one that is accepted."""
import os
import re
import subprocess
import sys
import unittest

import jig_binary

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(CORE, "skills", "retro", "scripts"))
import lookups  # noqa: E402
import timing  # noqa: E402

SCRIPTS = {"drive": os.path.join("skills", "implement-spec", "scripts", "drive.py"),
           "stage": os.path.join("skills", "implement", "scripts", "stage.py")}
NAMED = re.compile(r"`(?:python3 [^`\n]*?)?(drive|stage)\.py['\"]? ([a-z]+)")
JIG = re.compile(r"`(?:~/\.jig/bin/)?jig ([a-z][a-z-]*)")
PLACES = ("skills", "docs", "hooks", "scripts", "src", "agents", ".claude/skills", "README.md", "AGENTS.md", "CLAUDE.md")


def accepted(script):
    """The commands the script's own parser takes, from the choices its usage error lists."""
    r = subprocess.run([sys.executable, os.path.join(CORE, script), "no-such-command", "x"], capture_output=True,
                       text=True, cwd=CORE)
    listed, = re.findall(r"invalid choice: 'no-such-command' \(choose from ([^)]*)\)", r.stderr)
    return set(re.findall(r"[a-z]+", listed))


def jig_commands():
    r = subprocess.run([jig_binary.BINARY, "--help"], capture_output=True, text=True, check=True)
    return set(re.findall(r"^  jig ([a-z-]+)", r.stdout + r.stderr, re.M))


def setUpModule():
    jig_binary.setUpModule()


class NamedCommands(unittest.TestCase):
    def test_a_jig_command_is_labelled_as_a_script_run(self):
        for command, label in [
            ("~/.jig/bin/jig checks 32 1", "jig checks"),
            ("cd /repo && /home/x/.jig/bin/jig merge 32 1 --approved", "jig merge"),
            ("jig claim 32 1", "jig claim"),
            ("~/.jig/bin/jig report 32 1 r.md", "jig report"),
        ]:
            self.assertEqual(timing.label_of("Bash", {"command": command}, lookups.workflow_scripts(lookups.skills_root())), ("script", label), command)

    def test_the_commands_timing_labels_are_the_programs_own(self):
        self.assertEqual(set(lookups.workflow_scripts([])["jig"]), jig_commands())

    def test_every_command_named_is_one_the_script_accepts(self):
        known = {name: accepted(script) for name, script in SCRIPTS.items()}
        files = subprocess.run(["git", "ls-files", "-z", *PLACES], cwd=CORE, capture_output=True, text=True,
                               check=True).stdout.split("\0")
        unknown, seen, programs = [], 0, jig_commands()
        for path in filter(None, files):
            if "/upstream/" in path:
                continue
            with open(os.path.join(CORE, path), encoding="utf-8", errors="ignore") as f:
                text = f.read()
                unknown += [f"{path}: jig {command}" for command in JIG.findall(text) if command not in programs]
                for name, command in NAMED.findall(text):
                    seen += 1
                    if command not in known[name]:
                        unknown.append(f"{path}: {name}.py {command}")
        self.assertGreater(seen, 10)
        self.assertEqual(unknown, [])


if __name__ == "__main__":
    unittest.main()
