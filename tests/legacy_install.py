"""A developer's machine with the real v1.9.0 release installed, and an upstream that has released this checkout as
v9.0.0. Everything is under a temporary HOME."""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OLD, NEW = "v1.9.0", "v9.0.0"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "advice.detachedHead", "GIT_CONFIG_VALUE_0": "false"}
OFFICIAL = "https://github.com/arpydev/jig.git"
FAKE_GH = """#!/bin/sh
case "$1 $2" in
  "release download")
    while [ "$1" != --dir ]; do shift; done
    cp "$HOME/release/"* "$2" ;;
  "attestation verify") [ ! -e "$HOME/unproven" ] || { echo "no attestations found" >&2; exit 1; } ;;
esac
"""
LEFT_OUT = ("tests/", "website/", "agents/")
CACHES = ("__pycache__", "com.apple.python")
upstream = None


def run(args, env=None, cwd=None, check=True):
    r = subprocess.run(args, cwd=cwd, env=env or dict(os.environ, **GIT_ENV), capture_output=True, text=True,
                       stdin=subprocess.DEVNULL)
    if check and r.returncode:
        raise AssertionError(f"{args} exited {r.returncode}\n{r.stdout}{r.stderr}")
    return r


def write(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    if mode is not None:
        os.chmod(path, mode)


def read(path):
    with open(path) as f:
        return f.read()


def tree(root, skip=(), caches=False):
    """{path: (kind, permissions, content or target)} of everything under root, except the folders in skip, and
    Python's caches unless asked: running a guard at all leaves those."""
    out = {}
    for folder, folders, files in os.walk(root):
        folders[:] = [d for d in folders if os.path.join(folder, d) not in skip and (caches or d not in CACHES)]
        for path in (os.path.join(folder, name) for name in folders + files):
            info = os.lstat(path)
            if stat.S_ISLNK(info.st_mode):
                out[path] = ("link", None, os.readlink(path))
            elif stat.S_ISDIR(info.st_mode):
                out[path] = ("folder", stat.S_IMODE(info.st_mode), None)
            else:
                with open(path, "rb") as f:
                    out[path] = ("file", stat.S_IMODE(info.st_mode), f.read())
    return out


def release_this_checkout():
    """Release this checkout on top of the real v1.9.0. Without that tag nothing here can be proven, so it fails."""
    global upstream
    if run(["git", "rev-parse", "-q", "--verify", f"{OLD}^{{commit}}"], cwd=CORE, check=False).returncode:
        raise AssertionError(f"the upgrade tests start from the real {OLD}, and this clone doesn't have that tag. "
                             "Run: git fetch --tags. In GitHub Actions, give actions/checkout fetch-depth: 0")
    tmp = tempfile.mkdtemp()
    unittest.addModuleCleanup(shutil.rmtree, tmp)
    upstream = os.path.join(os.path.realpath(tmp), "upstream")
    run(["git", "clone", "-q", "--shared", "--no-checkout", CORE, upstream])
    run(["git", "checkout", "-q", "-B", "main", OLD], cwd=upstream)
    run(["git", "rm", "-rq", "."], cwd=upstream)
    for name in run(["git", "ls-files", "-coz", "--exclude-standard"], cwd=CORE).stdout.split("\0"):
        source, target = os.path.join(CORE, name), os.path.join(upstream, name)
        nested_worktree = name.endswith("/")
        if name and not nested_worktree and os.path.lexists(source) and not name.startswith(LEFT_OUT):
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(source, target, follow_symlinks=False)
    run(["git", "add", "-A"], cwd=upstream)
    run(["git", "commit", "-qm", NEW], cwd=upstream)
    run(["git", "tag", NEW], cwd=upstream)


class Legacy(unittest.TestCase):
    """v1.9.0 with a pack, the developer's own hook, skill and settings, and a project with overrides, a linked
    worktree, finished runs and grades. v9.0.0 drops the agent v1.9.0 has, so an upgrade removes something."""

    maxDiff = None
    claude = ".claude"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.user = os.path.join(os.path.realpath(tmp.name), "dev")
        self.home = os.path.join(self.user, self.claude)
        self.core = os.path.join(self.user, "jig")
        self.pack = os.path.join(self.user, "jig-pack")
        self.app = os.path.join(self.user, "app")
        self.runs = os.path.join(self.user, ".jig", "runs", "app", "runs")
        self.backup = os.path.join(self.home, "upgrade-backup")
        self.jig = os.path.join(self.user, ".jig", "bin", "jig")
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("CLAUDE_HOME", "CLAUDE_CODE_SESSION_ID", "JIG_SESSION_ID", "JIG_BIN_DIR")}
        self.env.update(GIT_ENV, HOME=self.user, PATH=os.path.join(self.user, "tools") + os.pathsep + os.environ["PATH"])
        if self.claude != ".claude":
            self.env["CLAUDE_HOME"] = self.home
        self.make_developer()
        self.make_project()
        run([os.path.join(self.core, "install.sh"), "--pack", self.pack, "--owner", "no"], self.env)
        self.fetched = os.path.join(self.user, ".jig", "upgrade")
        self.script = os.path.join(self.fetched, "upgrade.py")
        os.makedirs(self.fetched)
        archive = os.path.join(self.user, "tools", "scripts.tar")
        self.git(self.core, "archive", "-o", archive, NEW, "scripts")
        run(["tar", "-xf", archive, "-C", self.fetched, "--strip-components=1"])

    def git(self, cwd, *args, check=True):
        return run(["git", *args], self.env, cwd, check).stdout

    def repo(self, path):
        self.git(path, "init", "-q", "-b", "main")
        self.git(path, "add", "-A")
        self.git(path, "commit", "-qm", "first")

    def make_developer(self):
        write(os.path.join(self.user, "tools", "gh"), FAKE_GH, 0o755)
        run(["git", "clone", "-q", upstream, self.core], self.env)
        self.git(self.core, "checkout", "-q", OLD)
        shutil.copytree(os.path.join(CORE, "tests", "fixtures", "pack"), self.pack)
        self.repo(self.pack)
        write(self.path("hooks", "mine.py"), "import sys\nsys.stdin.read()\n")
        write(self.path("skills", "my-skill", "SKILL.md"), "---\nname: my-skill\n---\n")
        write(self.path("CLAUDE.md"), "# Mine\n\nBe kind.\n", 0o640)
        self.my_hook = {"type": "command", "command": f"python3 {self.path('hooks', 'mine.py')}", "timeout": 3}
        write(self.path("settings.json"), json.dumps(
            {"theme": "dark", "env": {"TOKEN": "local-secret"}, "permissions": {"additionalDirectories": ["/mine"]},
             "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [self.my_hook]}]}}))

    def make_project(self):
        write(os.path.join(self.app, ".claude", "workflow.json"), json.dumps(
            {"version": 1, "checks": "true", "runData": "~/.jig/runs/app", "steps": {"grill": ["grill.md"]}}))
        write(os.path.join(self.app, "grill.md"), "Ask about money.\n")
        self.repo(self.app)
        self.git(self.app, "worktree", "add", "-q", "-b", "side", self.app + "-worktrees/side")
        write(os.path.join(self.runs, "7-implement.json"), json.dumps(
            {"run": "7", "phase": "retro", "stage": "C", "sessions": ["s1"], "ended_sessions": [], "stay": [],
             "finished": "2026-12-01"}))
        self.write_spec_run(retro="done")
        shutil.copy(os.path.join(CORE, "tests", "fixtures", "bench", "grades.md"), os.path.dirname(self.runs))

    def write_spec_run(self, retro):
        """A spec run in v1.9.0's shape: every step over, the optional first one never marked, the retro as given."""
        steps = {s: {"state": "done"} for s in ("tickets", "review", "e2e", "grade", "pr", "cleanup")}
        write(os.path.join(self.runs, "spec-state.json"), json.dumps(
            {"spec": "spec", "tickets": {}, "steps": {"explore": {"state": "pending"}, **steps, "retro": {"state": retro}}}))

    def upgrade(self, *args):
        return run([sys.executable, "-I", self.script, *args], self.env, self.user, check=False)

    def upgraded(self, *args):
        r = self.upgrade(*args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def refused(self, reason, *args):
        """The command stops and says why, and every file under the user's home is as it was."""
        before = self.everything()
        r = self.upgrade(*args)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"STOPPED +.*" + reason)
        self.assert_same(self.everything(), before)
        return r.stdout

    def assert_same(self, now, before):
        self.assertEqual(sorted(p for p in {*now, *before} if now.get(p) != before.get(p)), [], "these paths differ")

    def everything(self):
        return tree(self.user)

    def installed(self):
        """Everything but the core's git data and the backup: what an upgrade may change and a rollback restores."""
        return tree(self.user, (os.path.join(self.core, ".git"), self.backup))

    def version(self):
        return self.git(self.core, "describe", "--tags", "--exact-match", check=False).strip()

    def assert_guarded(self):
        r = run([sys.executable, "-B", os.path.join(self.core, "scripts", "doctor.py")], self.env, check=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def path(self, *names):
        return os.path.join(self.home, *names)

    def settings(self):
        return json.loads(read(self.path("settings.json")))

    def change_settings(self, change):
        settings = self.settings()
        change(settings)
        write(self.path("settings.json"), json.dumps(settings))

    def commands(self, event):
        return [h["command"] for g in self.settings()["hooks"].get(event, []) for h in g["hooks"]]

    def release_again(self, name, text):
        """Release v9.0.0 again in the core's clone, with one file changed."""
        self.git(self.core, "checkout", "-q", NEW)
        write(os.path.join(self.core, name), text)
        self.git(self.core, "commit", "-qam", "again")
        self.git(self.core, "tag", "-f", NEW)
        self.git(self.core, "checkout", "-q", OLD)

    def publish_binary(self):
        """Give v9.0.0 a binary for this machine, and the core the official remote its installer asks for."""
        machine = {"x86_64": "linux-x86_64", "aarch64": "linux-arm64"}.get(os.uname().machine)
        if os.uname().sysname != "Linux" or not machine:
            self.skipTest("releases carry Linux binaries only")
        self.git(self.core, "remote", "set-url", "origin", OFFICIAL)
        name, program = f"jig-{NEW}-{machine}", f'#!/bin/sh\necho "jig {NEW}"\n'
        write(os.path.join(self.user, "release", name), program)
        write(os.path.join(self.user, "release", "SHA256SUMS"), f"{hashlib.sha256(program.encode()).hexdigest()}  {name}\n")
