"""A stand-in for the model and the developer working one ticket, for tests of `jig implement`.

`Player` does what the implement skill says at each phase with the real `stage.py`, `jig` and git: it saves the
criteria, plan and handoff, builds a file, writes a made-up review with one finding, fixes it, and grades from the
real transcripts. It takes its commands from the instructions `jig` gave it, so a wrong one fails the test.

fake_host.py hands a session over to `turn` when FAKE_TICKET is set. FAKE_NO names the phase whose start the
developer refuses, in a terminal. FAKE_HANG_AT names one that is still being asked about when the test kills it.
FAKE_FREE names a phase whose first session frees the run; FAKE_TAKEN names the phase whose session another takes the run from; FAKE_TOOK one that takes it from a stopped one."""
import json
import os
import re
import signal
import subprocess
import sys
import time

import jig_binary

STAGES = {"grill": "A", "plan": "A", "build": "B", "review": "C", "deploy": "D", "verify": "D", "retro": "D"}
WAITS = 3
PLAN = "# 7 plan\n\n## Changes\n\n| Change | Why |\n|---|---|\n| `greet()` takes a name | AC1 |\n"
HANDOFF = "# 7 handoff: next is {}\n\n## Decisions\n\n- Greet by first name.\n\n## Open questions\n\nNone.\n"
REFUSED = "Stopping here."
FINDING = "Finding 1: an empty name is greeted."


def write(path, text):
    with open(path, "w") as f:
        f.write(text)


def transcript(env, session, prompt, said):
    path = os.path.join(env["CLAUDE_CONFIG_DIR"], "projects", "-some-project", f"{session}.jsonl")
    rows = [{"type": "user", "message": {"role": "user", "content": prompt}},
            {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": said}]}}]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        f.writelines(json.dumps(row) + "\n" for row in rows)


class Player:
    """One turn of a session. developer answers "may <phase> start?"; None means nobody can answer here."""

    def __init__(self, prompt, session, env, cwd, developer=None, host="claude"):
        self.prompt, self.session, self.cwd, self.developer, self.host = prompt, session, cwd, developer, host
        mine = {"claude": {"CLAUDE_CODE_SESSION_ID": session, "CLAUDECODE": "1"},
                "codex": {"CODEX_THREAD_ID": session, "JIG_SESSION_ID": session}}[host]
        self.env = {**env, **mine}
        self.data = env["FAKE_DATA"]
        self.jig = (re.findall(r"`(\S*jig) advance 7", prompt) or [os.path.join(env["JIG_BIN_DIR"], "jig")])[0]

    @staticmethod
    def read(path):
        with open(path) as f:
            return f.read()

    def file(self, name):
        return os.path.join(self.data, "runs", f"7-{name}")

    def state(self):
        return json.loads(self.read(self.file("implement.json")))

    def place(self):
        worktree = (self.state().get("owner") or {}).get("worktree")
        return worktree if worktree and os.path.isdir(worktree) else self.cwd

    def run(self, *command, cwd=None, codes=(0,)):
        r = subprocess.run(command, cwd=cwd or self.place(), env=self.env, capture_output=True, text=True)
        if r.returncode not in codes:
            raise AssertionError(f"{command} exited {r.returncode}:\n{r.stdout}{r.stderr}")
        return r

    def stage(self, *args, **options):
        path = os.path.join(self.env["CLAUDE_HOME"], "skills", "implement", "scripts", "stage.py")
        return self.run(sys.executable, path, *args, **options)

    def over(self):
        return self.session in self.state()["ended_sessions"]

    def look_up(self, phase):
        """Look up this project's additions as the skill `jig` named says to, and log what there is to read."""
        for skill in re.findall(r"Read (\S.*?SKILL\.md) and follow it", self.prompt):
            [step] = re.findall(r"Each phase starts with `settings\.py steps <(\w+)>`: read each file", self.read(skill))
            script = os.path.join(self.env["CLAUDE_HOME"], "skills", "setup-workflow", "scripts", "settings.py")
            found = self.run(sys.executable, script, "steps", {"phase": phase}[step]).stdout
            with open(self.env["FAKE_LOG"] + ".steps", "a") as f:
                f.write(json.dumps([self.session, phase, found]) + "\n")

    def play(self):
        """Work until the turn ends; returns the session's last message."""
        joins = re.search(r"`(python3 [^`]*stage\.py'? start 7)`", self.prompt)
        if joins:
            where = self.place() if os.path.exists(self.file("implement.json")) else self.cwd
            self.run("bash", "-c", joins[1], cwd=where)
        while True:
            phase = self.state()["phase"]
            self.look_up(phase)
            if self.env.get("FAKE_FREE") == phase and not self.state().get("freed"):
                return self.free(phase)
            if self.env.get("FAKE_TAKEN") == phase:
                self.took_over(self.session)
                return "Another session took over."
            if self.env.get("FAKE_TOOK") == phase:
                self.took_over("gone")
            said = getattr(self, phase)()
            if self.state().get("finished"):
                return "The run is finished."
            if said or self.over() or not self.developer:
                return said or "The stage is done."

    def free(self, phase):
        """Free the run mid-stage and end the turn, leaving the next session to `jig`."""
        write(self.file("handoff.md"), HANDOFF.format(phase))
        self.run(self.jig, "free", "7")
        self.try_to_open_the_next_session()
        return "I freed the run."

    def try_to_open_the_next_session(self):
        """Ask the stage guard, while `jig` still has this session open, and log what it answers."""
        core = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        argv = ["sh", os.path.join(core, "hooks", "jig-guard.sh"), "stage"]
        for command in ("jig implement 7", "~/.jig/bin/jig implement 7 --approved review"):
            event = dict(hook_event_name="PreToolUse", tool_name="Bash", tool_input={"command": command},
                         session_id=self.session, cwd=self.place())
            r = subprocess.run(argv, input=json.dumps(event), capture_output=True, text=True, check=True, env=self.env)
            decision = json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] if r.stdout else None
            with open(self.env["FAKE_LOG"] + ".guard", "a") as f:
                f.write(json.dumps([command, decision]) + "\n")

    def took_over(self, session):
        """What `override take-over` in another session leaves in the run's state."""
        state = self.state()
        for key in ("ended_sessions", "taken_over"):
            state[key] = list(dict.fromkeys([*state.get(key, []), session]))
        write(self.file("implement.json"), json.dumps(state))
        if self.env.get("FAKE_LATER"):
            self.another_run_opens()

    def another_run_opens(self):
        """Another run's stage, opened after this one."""
        launches = os.path.join(os.path.dirname(os.path.dirname(self.file("implement.json"))), "launches")
        first = sorted(name for name in os.listdir(launches) if name.endswith(".json"))[0]
        with open(os.path.join(launches, first)) as f:
            record = json.load(f)
        record.update(id="zz-other", run="8", started=record["started"] + 60, session="other")
        write(os.path.join(launches, "zz-other.json"), json.dumps(record))

    def move(self, phase):
        """Move the run on, asking the developer where it waits; returns the last message when it stops there."""
        if STAGES[phase] > STAGES[self.state()["phase"]]:
            write(self.file("handoff.md"), HANDOFF.format(phase))
        r = self.run(self.jig, "advance", "7", phase, codes=(0, WAITS))
        if r.returncode != WAITS:
            return None
        if not self.developer:
            return f"May I start the {phase} phase?"
        if not self.developer(phase):
            return REFUSED
        self.run(self.jig, "advance", "7", phase, "--approved")
        return None

    def grill(self):
        self.run("gh", "issue", "view", "7")
        self.stage("knowledge", "7", "src")
        self.stage("about", "7", "feature", "Greet by name")
        write(self.file("criteria.md"), "- AC1: `greet` says the name.\n")
        self.stage("criteria", "7", self.file("criteria.md"))
        return self.move("plan")

    def plan(self):
        write(self.file("plan.md"), PLAN)
        return self.move("build")

    def build(self):
        if not self.state()["owner"]["worktree"]:
            [folder] = re.findall(r"cut the branch in a new worktree at `([^`]+)`", self.prompt)
            self.run("git", "worktree", "add", "-q", folder, "-b", "claude/7", "--no-track", "main")
            self.stage("start", "7", cwd=folder)
        fixing = os.path.exists(self.file("review-1.md"))
        write(os.path.join(self.place(), "greet.py"), "fixed\n" if fixing else "built\n")
        self.run("git", "add", "greet.py")
        if self.run("git", "status", "--porcelain").stdout:
            self.run("git", "commit", "-q", "-m", "Fix finding 1" if fixing else "Greet by name")
        self.stage("done", "7", "Finding 1 fixed" if fixing else "greet: tests pass")
        return self.move("review")

    def review(self):
        if not os.path.exists(self.file("review-1.md")):
            write(self.file("review-1.md"), FINDING)
        if "Fix finding 1" not in self.run("git", "log", "--format=%s").stdout:
            if not self.developer and "please fix finding 1" not in self.prompt:
                return FINDING + " Shall I fix it?"
            return self.move("build")
        write(self.file("review-2.md"), "No findings.")
        write(self.file("review.md"), jig_binary.CLEAN_REVIEW)
        self.run(sys.executable, os.path.join(self.env["CLAUDE_HOME"], "skills", "setup-workflow", "scripts", "checks.py"))
        write(self.file("pr-body.md"), "- Greets by name\n")
        return self.move("verify")

    def verify(self):
        write(self.file("verify.md"), "# 7 verify\n\n## Not tested\n\n- Nothing.\n")
        self.stage("done", "7", "AC1: greeted by name")
        self.run(self.jig, "advance", "7", "retro", codes=(0, 1, WAITS))
        if not self.developer:
            return "No findings are left. It is ready to go out."
        for command in outward(self.prompt):
            self.run("bash", "-c", command)
        return self.move("retro")

    def retro(self):
        script = os.path.join(self.env["CLAUDE_HOME"], "skills", "grade-run", "scripts", "transcript.py")
        transcript(self.env, self.session, self.prompt, "At the retro.")
        write(self.file("grade.md"), self.run(sys.executable, script, "--run", "7").stdout)
        if not self.developer and "finish the run" not in self.prompt:
            return "Graded. I propose no changes. Shall I close the run?"
        self.stage("finish", "7")
        return None


def outward(text):
    """The commands `jig` says are left to send the work out, with the pull request's title filled in."""
    return [command.replace("<title>", "Greet by name")
            for command in re.findall(r"`((?:git -C|gh pr (?:create|edit)) [^`]+)`", text)]


def answers(phase):
    if os.environ.get("FAKE_HANG_AT") == phase:
        time.sleep(60)
    return os.environ.get("FAKE_NO") != phase


def end_turn(args, session, patience):
    """End an interactive turn as Claude does, running its Stop hooks, and wait there for `jig` to close it."""
    def close(*_):
        with open(os.environ["FAKE_LOG"] + ".closed", "a") as f:
            f.write(session + "\n")
        os._exit(143)

    signal.signal(signal.SIGTERM, close)
    settings = json.loads(args[args.index("--settings") + 1])
    for group in settings["hooks"]["Stop"]:
        for hook in group["hooks"]:
            subprocess.run(["sh", "-c", hook["command"]], check=True)
    time.sleep(patience)


def turn(host, args, prompt, session, headless):
    """A whole turn of a session `jig` opened; returns the last message."""
    player = Player(prompt, session, dict(os.environ), os.getcwd(), None if headless else answers, host)
    said = player.play()
    if host == "claude":
        transcript(os.environ, session, prompt, said)
    if not headless:
        print(said, flush=True)
        if host == "claude":
            end_turn(args, session, patience=0.6 if said == REFUSED else 20)
    return said
