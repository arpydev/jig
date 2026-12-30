"""The `jig` program the tests run: this checkout's debug build, from its own folder or installed in a home of theirs."""
import fcntl
import filecmp
import functools
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDER = os.path.join(CORE, "target", "debug")
BINARY = os.path.join(FOLDER, "jig")
LOGS = tempfile.TemporaryDirectory()


FACTS = ("--kind", "feature", "--title", "A run")


def with_facts(args):
    """`drive.py start` needs a kind and a title: a test's start that names none gets these."""
    return (args[0], *FACTS, *args[1:]) if args[:1] == ("start",) else args


def setUpModule():
    """Build BINARY while other test modules use it. Cargo on macOS removes and copies its output on every build, so
    it builds in a folder of its own, and BINARY is replaced in one step, only when it changed."""
    if not shutil.which("cargo"):
        raise unittest.SkipTest("cargo not installed")
    apart = os.path.join(CORE, "target", "tests")
    built = os.path.join(apart, "debug", "jig")
    os.makedirs(apart, exist_ok=True)
    os.makedirs(FOLDER, exist_ok=True)
    with open(os.path.join(apart, "build.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        subprocess.run(["cargo", "build", "-q", "--manifest-path", os.path.join(CORE, "Cargo.toml"),
                        "--target-dir", apart], check=True)
        if not os.path.exists(BINARY) or not filecmp.cmp(built, BINARY, shallow=False):
            shutil.copy2(built, BINARY + ".new")
            os.replace(BINARY + ".new", BINARY)


LAUNCHED = {"run-guard": "run", "stage-guard": "stage", "page-guard": "page",
            **{f"{name}-guard.py": name for name in ("zsh", "inline", "git", "outbound", "docs", "comment")}}


@functools.cache
def built():
    setUpModule()


def guard(hooks, name, env=None):
    """(argv, environment) of a guard's hook: a guard `jig` answers goes through the launcher to this build."""
    if name not in LAUNCHED:
        return [sys.executable, "-I", os.path.join(hooks, name)], env
    built()
    env = dict(os.environ if env is None else env, JIG_BIN_DIR=FOLDER)
    env.setdefault("JIG_OVERRIDES_LOG", os.path.join(LOGS.name, "overrides.jsonl"))
    return ["sh", os.path.join(hooks, "jig-guard.sh"), LAUNCHED[name]], env


def unread():
    """An output whose reader has gone, so every write to it fails."""
    reader, writer = os.pipe()
    os.close(reader)
    return open(writer, "w")


def template(reference):
    """What an implement reference file says to write: its one `markdown` block."""
    with open(os.path.join(CORE, "skills", "implement", "references", reference)) as f:
        block, = re.findall(r"^```markdown\n(.*?)^```$", f.read(), re.M | re.S)
    return block


def install_skills(home):
    """Link the skills into home as install.sh does; returns the folder they are in."""
    skills = os.path.join(home, ".claude", "skills")
    os.makedirs(skills)
    for name in os.listdir(os.path.join(CORE, "skills")):
        os.symlink(os.path.join(CORE, "skills", name), os.path.join(skills, name))
    return skills


def install(home):
    """The skills and the program, each where install.sh puts it."""
    os.makedirs(os.path.join(home, ".jig", "bin"))
    shutil.copy2(BINARY, os.path.join(home, ".jig", "bin", "jig"))
    return install_skills(home)


MOVES = {"advance": ["--approved"], "reopen": ["--reopen"], "check": ["--check"]}
CLEAN_REVIEW = "".join(f"## {name}\n\n### Findings\n\nNo findings\n\n" for name in ("Spec", "Correctness"))


def as_session(args, session):
    """A `jig` command, run as <session>."""
    named = [f"JIG_SESSION_ID={session}"] if session else []
    return ["env", *named, BINARY, *args]


class Commands:
    """For a test case with `root` and `env`: `jig` run on its repository."""

    program = BINARY

    def jig(self, *args):
        return subprocess.run([self.program, *args], cwd=self.root, capture_output=True, text=True, env=self.env)

    def jig_ok(self, *args):
        r = self.jig(*args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout
