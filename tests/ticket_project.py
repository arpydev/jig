"""The disposable project `jig implement`'s tests share: the workflow project with every core skill, a local remote, a
fake tracker, and sessions that work the ticket (fake_ticket.py). No real host, tracker or remote is reached."""
import json
import os
import re
import subprocess
import sys

import fake_ticket
import fake_tracker
from fake_host import BINARY, CORE
from workflow_project import Workflows

HOOKS = os.path.join(CORE, "hooks")
LIVE = "live-session"


def judged(name, session, command=None, tool="Bash", cwd="/tmp", env=None, **given):
    """A guard's (decision, reason) on one call, each None when it lets it go ahead."""
    event = {"session_id": session, "cwd": cwd, "tool_name": tool, "tool_input": given or {"command": command}}
    r = subprocess.run([sys.executable, "-I", os.path.join(HOOKS, name)], input=json.dumps(event), env=env,
                       capture_output=True, text=True, check=True)
    answer = json.loads(r.stdout or "{}").get("hookSpecificOutput", {})
    return answer.get("permissionDecision"), answer.get("permissionDecisionReason")


def hook(*args, **given):
    """A guard's decision on one call, or None when it lets it go ahead."""
    return judged(*args, **given)[0]


class Tickets(Workflows):
    def setUp(self):
        super().setUp()
        for skill in os.listdir(os.path.join(CORE, "skills")):
            path = os.path.join(self.home, "skills", skill)
            if not os.path.exists(path):
                os.symlink(os.path.join(CORE, "skills", skill), path)
        self.tracker, self.remote = os.path.join(self.tmp, "tracker.json"), os.path.join(self.tmp, "remote.git")
        self.tree = os.path.join(os.path.dirname(self.tmp), "trees", "7")
        ident = {f"GIT_{who}_{what}": "t@example.invalid" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}
        self.env.update(ident, CLAUDE_CONFIG_DIR=self.home, FAKE_TICKET="1", FAKE_TRACKER=self.tracker, FAKE_DATA=self.data,
                        JIG_BIN_DIR=os.path.dirname(BINARY), KNOWLEDGE_DIR=os.path.join(self.tmp, "knowledge"),
                        WORKFLOW_CORE=os.path.join(self.tmp, "no-core"), JIG_RUNS_ROOT=os.path.join(self.tmp, "no-runs"),
                        JIG_OVERRIDES_LOG=os.path.join(self.tmp, "overrides.jsonl"))
        self.save_settings(checks="true", worktreeFolder=os.path.dirname(self.tree), tracker={"kind": "github", "tickets": "gh issue view <n>"})
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        self.git("init", "-q", "--bare", self.remote)
        self.git("remote", "add", "origin", self.remote)

    def install(self, *hosts):
        super().install(*hosts)
        fake_tracker.install(self.bin)

    def git(self, *args, cwd=None):
        r = subprocess.run(["git", *args], cwd=cwd or self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def state(self):
        with open(self.run_file("7-implement.json")) as f:
            return json.load(f)

    def set_state(self, **changes):
        state = {**self.state(), **changes}
        with open(self.run_file("7-implement.json"), "w") as f:
            json.dump({key: value for key, value in state.items() if value is not None}, f)

    def pull_requests(self):
        return fake_tracker.read(self.tracker).get("prs", [])

    def merge(self):
        """The developer merges the pull request, and GitHub deletes its branch."""
        tracker = fake_tracker.read(self.tracker)
        tracker["prs"][0].update(state="MERGED", oid=self.git("rev-parse", "claude/7"))
        fake_tracker.save(self.tracker, tracker)
        self.git("push", "-q", "origin", "--delete", "claude/7")

    def commit(self):
        self.git("commit", "-q", "--allow-empty", "-m", "more", cwd=self.tree)
        return self.git("rev-parse", "HEAD", cwd=self.tree)

    def closed(self):
        path = self.log + ".closed"
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return f.read().split()

    def flag(self, call, name):
        """The value after a flag of a call to a host, or None."""
        return call["args"][call["args"].index(name) + 1] if name in call["args"] else None

    def in_session(self, *args, session=LIVE, **env):
        return self.piped("implement", *args, CLAUDE_CODE_SESSION_ID=session, CLAUDECODE="1", **env)

    def says(self, *args, code=0, **options):
        r = self.in_session(*args, **options)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def grill_and_plan(self):
        """Stage A as the running session works it, from the instructions `jig` prints, with the developer's yes."""
        told = self.says("7")
        said = fake_ticket.Player(told, LIVE, self.env, self.root, lambda phase: True).play()
        fake_ticket.transcript(self.env, LIVE, told, said)
        return told

    def run_as_told(self, text):
        """Run what the open session was told to send the work out with, as its guards allow: each asks first."""
        commands = fake_ticket.outward(text)
        for command in commands:
            self.assertIsNone(hook("stage-guard.py", LIVE, command, cwd=self.root, env=self.env), command)
            self.assertEqual(hook("outbound-guard.py", LIVE, command, cwd=self.root, env=self.env), "ask", command)
            subprocess.run(["bash", "-c", command], cwd=self.root, env=self.env, check=True, capture_output=True)
        return [re.match(r"git|gh", command)[0] for command in commands]

    def at_review(self):
        """The run at its first review, whose finding waits for the developer: returns what the open session is told."""
        self.grill_and_plan()
        self.says("7")
        self.says("7", "--approved", "verify")
        return self.says("7", "--approved", "review")

    def ready_to_go_out(self):
        """The run with its finding fixed and reviewed again, before anything is pushed."""
        self.at_review()
        self.says("7", "--say", "please fix finding 1")
        self.says("7", "--approved", "verify")
        return self.says("7", "--approved", "review")
