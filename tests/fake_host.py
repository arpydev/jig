"""A stand-in for both host programs, and the disposable project the launch tests run `jig` in.

Installed as `claude` or `codex`, it logs each call, saves a session where the real host does, and in
unattended mode replays a stream recorded from that host (tests/fixtures/hosts). FAKE_* variables change it:
FAKE_LATE and FAKE_DEAF say when words
streamed in are read, FAKE_DROP leaves once they
are read with no result for them, FAKE_STAY names a file
to wait for between reading them and the result, FAKE_FAIL makes a later turn report a failure (see `talk`), FAKE_STREAM names the recording, FAKE_UNSAVED saves no session, FAKE_HANG waits after saving, FAKE_HOLD
names a file it waits for, FAKE_CUT stops
before the result, FAKE_SILENT prints nothing, FAKE_EXIT sets the exit code, FAKE_LOCKS names a launches folder
it makes read-only before printing, then waits. FAKE_TICKET has fake_ticket.py work the ticket in it."""
import fcntl
import json
import os
import pty
import re
import select
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest

import fake_ticket
import jig_binary

HERE = os.path.dirname(os.path.realpath(__file__))
CORE = os.path.dirname(HERE)
BINARY = os.path.join(CORE, "target", "debug", "jig")
RECORDED = {"claude": os.path.join(HERE, "fixtures", "hosts", "claude-2.1.355"),
            "codex": os.path.join(HERE, "fixtures", "hosts", "codex-0.179.0")}
HOSTS = ("claude", "codex")
SESSION_VARS = {"claude": "CLAUDE_CODE_SESSION_ID", "codex": "CODEX_THREAD_ID"}


def calls(log):
    if not os.path.exists(log):
        return []
    with open(log) as f:
        return [json.loads(line) for line in f]


def read_json(path):
    with open(path) as f:
        return json.load(f)


def recorded(host, name):
    with open(os.path.join(RECORDED[host], f"{name}.jsonl")) as f:
        return f.read()


def fake_session(host, args, log):
    if "resume" in args or "--resume" in args:
        return next(a for a in args if re.fullmatch(r"[0-9a-f-]{36}", a))
    if host == "claude":
        return args[args.index("--session-id") + 1]
    return f"01a29e4c-0000-7000-8000-{len(calls(log)):012d}"


def save_session(host, session, prompt):
    if host == "claude":
        folder = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "projects", "-some-project")
        name, text = f"{session}.jsonl", ""
    else:
        folder = os.path.join(os.environ["CODEX_HOME"], "sessions", "2026", "12", "22")
        name = f"rollout-2026-12-22T15-08-50-{session}.jsonl"
        meta, message = map(json.loads, recorded("codex", "saved-session").splitlines())
        meta["payload"].update(id=session, session_id=session)
        message["payload"]["content"][0]["text"] = prompt
        text = json.dumps(meta) + "\n" + json.dumps(message) + "\n"
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), "a") as f:
        f.write(text)


class Input:
    """A host's streamed input: one user row a line, read as the real host reads it, until jig closes it."""

    def __init__(self):
        self.held, self.open = b"", True

    def _fill(self, wait):
        while self.open and select.select([0], [], [], wait)[0]:
            chunk = os.read(0, 65536)
            self.held, self.open = self.held + chunk, bool(chunk)
            wait = 0

    def _take(self):
        *whole, self.held = self.held.split(b"\n")
        return [json.loads(line)["message"]["content"] for line in whole]

    def first(self):
        while self.open and b"\n" not in self.held:
            self._fill(None)
        line, self.held = self.held.split(b"\n", 1)
        return json.loads(line)["message"]["content"]

    def ready(self):
        """What has arrived by now, without waiting."""
        self._fill(0)
        return self._take()

    def rest(self):
        """Each later line, until jig closes the input."""
        while self.open or b"\n" in self.held:
            if b"\n" not in self.held:
                self._fill(None)
            yield from self._take()


def replay(text):
    return json.dumps({"type": "user", "message": {"role": "user", "content": text}, "parent_tool_use_id": None,
                       "isReplay": True})


def answer_to(session):
    failed = "FAKE_FAIL" in os.environ
    return json.dumps({"type": "result", "subtype": "error" if failed else "success", "is_error": failed,
                       "result": "LATE ANSWER", "session_id": session})


def wait_for_file(name):
    """Wait for the file a FAKE_* variable names, or leave once its folder is gone: the test has ended."""
    path = os.environ.get(name)
    while path and not os.path.exists(path):
        if not os.path.isdir(os.path.dirname(path)):
            sys.exit(1)
        time.sleep(0.02)


def talk(lines, words, session):
    """Print a streamed turn. Words already in are read mid-turn, or with FAKE_LATE after the result, in a turn of
    their own; FAKE_DEAF leaves without reading them."""
    late = "FAKE_LATE" in os.environ
    if "FAKE_DEAF" in os.environ:
        return print("\n".join(lines + ([answer_to(session)] if "FAKE_FAIL" in os.environ else [])), flush=True)
    early = words.ready()
    cut = "FAKE_DROP" in os.environ
    result = next((i for i, line in enumerate(lines) if '"type":"result"' in line), len(lines))
    if not late:
        print("\n".join(lines[:result] + [replay(text) for text in early]), flush=True)
        wait_for_file("FAKE_STAY")
        lines = [] if cut else lines[result:]
    print("\n".join(lines), flush=True)
    for text in early if late else []:
        print("\n".join([replay(text)] + ([] if cut else [answer_to(session)])), flush=True)
    if cut:
        return
    for text in words.rest():
        print("\n".join([replay(text), answer_to(session)]), flush=True)


def host_main():
    host, args, log = os.path.basename(sys.argv[0]), sys.argv[1:], os.environ["FAKE_LOG"]
    headless = "-p" in args or "exec" in args
    words = Input() if "--input-format" in args else None
    prompt = words.first() if words else sys.stdin.read() if headless else args[-1]
    session = fake_session(host, args, log)
    call = {"host": host, "args": args, "prompt": prompt, "cwd": os.getcwd(), "session": session, "pid": os.getpid(),
            "inherited": [v for v in (*SESSION_VARS.values(), "JIG_SESSION_ID") if v in os.environ]}
    if "FAKE_UNSAVED" not in os.environ:
        save_session(host, session, prompt)
    with open(log, "a") as f:
        f.write(json.dumps(call) + "\n")
    if "FAKE_HANG" in os.environ:
        time.sleep(60)
    wait_for_file("FAKE_HOLD")
    said = fake_ticket.turn(host, args, prompt, session, headless) if "FAKE_TICKET" in os.environ else None
    if headless:
        stream = recorded(host, os.environ.get("FAKE_STREAM", "command"))
        if said:
            stream = stream.replace('"DONE"', json.dumps(said))
        [mine] = set(re.findall(r'"(?:session|thread)_id":"([^"]+)"', stream))
        lines = stream.replace(mine, session).splitlines()
        if "FAKE_CUT" in os.environ:
            lines = [line for line in lines if '"type":"result"' not in line and "turn.completed" not in line]
        if "FAKE_LOCKS" in os.environ:
            with open(os.path.join(os.environ["FAKE_LOCKS"], ".lock")) as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                os.chmod(os.environ["FAKE_LOCKS"], 0o500)
        if words and "FAKE_SILENT" not in os.environ and "FAKE_CUT" not in os.environ:
            talk([replay(prompt), *lines], words, session)
        else:
            print("" if "FAKE_SILENT" in os.environ else "\n".join(lines), flush=True)
        if "FAKE_LOCKS" in os.environ:
            time.sleep(60)
    sys.exit(int(os.environ.get("FAKE_EXIT", "0")))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


build = jig_binary.setUpModule


class Project(unittest.TestCase):
    """A repository with settings, a pack step and a skill, in a folder whose name has a space."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.join(os.path.realpath(tmp.name), "with space")
        self.root, self.bin = os.path.join(self.tmp, "repo"), os.path.join(self.tmp, "bin")
        self.home, self.log = os.path.join(self.tmp, "home"), os.path.join(self.tmp, "calls.jsonl")
        self.data = os.path.join(self.tmp, "run data")
        os.makedirs(self.root)
        subprocess.run(["git", "init", "-q", "-b", "main", self.root], check=True)
        settings = {"runData": self.data, "steps": {"grill": ["skill:pack-questions", "docs/pack grill.md"]}}
        write(os.path.join(self.root, ".jig", "workflow.json"), json.dumps(settings))
        write(os.path.join(self.root, "docs", "pack grill.md"), "Ask about colour.\n")
        for skill in ("grilling", "pack-questions"):
            write(os.path.join(self.home, "skills", skill, "SKILL.md"), f"{skill}\n")
        self.env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": os.path.join(self.tmp, "user"),
                    "CLAUDE_HOME": self.home, "CLAUDE_CONFIG_DIR": os.path.join(self.tmp, "claude"),
                    "CODEX_HOME": os.path.join(self.tmp, "codex"), "FAKE_LOG": self.log}
        self.install("claude", "codex")

    def install(self, *hosts):
        shutil.rmtree(self.bin, ignore_errors=True)
        os.makedirs(self.bin)
        for host in hosts:
            path = os.path.join(self.bin, host)
            write(path, f"#!{sys.executable}\nimport sys\nsys.path.insert(0, {HERE!r})\n"
                        "import fake_host\nfake_host.host_main()\n")
            os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

    def calls(self):
        return calls(self.log)

    def records(self):
        folder = os.path.join(self.data, "launches")
        names = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
        return [read_json(os.path.join(folder, n)) for n in names if n.endswith(".json")]

    def record(self):
        [record] = self.records()
        return record

    def piped(self, *args, cwd=None, **env):
        """Run jig as an agent's tool call does: no terminal."""
        return subprocess.run([BINARY, *args], cwd=cwd or self.root, env={**self.env, **env}, text=True,
                              capture_output=True, stdin=subprocess.DEVNULL, timeout=30)

    def open_terminal(self, *args, **env):
        master, slave = pty.openpty()
        process = subprocess.Popen([BINARY, *args], cwd=self.root, env={**self.env, **env}, stdin=slave, stdout=slave,
                                   stderr=slave, start_new_session=True)
        os.close(slave)
        return process, master

    def terminal(self, *args, typed="", **env):
        """Run jig in a terminal and type into it: (exit code, everything shown)."""
        process, master = self.open_terminal(*args, **env)
        os.write(master, typed.encode())
        shown, deadline = b"", time.time() + 30
        while True:
            if not select.select([master], [], [], max(0, deadline - time.time()))[0]:
                process.kill()
                self.fail(f"jig is still waiting after: {shown.decode()}")
            try:
                chunk = os.read(master, 65536)
            except OSError:
                break
            if not chunk:
                break
            shown += chunk
        os.close(master)
        return process.wait(timeout=30), shown.decode().replace("\r\n", "\n")

    def wait_for(self, ready):
        deadline = time.time() + 30
        while not ready():
            self.assertLess(time.time(), deadline, "the host never started")
            time.sleep(0.02)

    def kill_jig(self, process, also_host=True):
        """Kill jig, and unless told otherwise the host it started, once the host has saved its session."""
        self.wait_for(lambda: self.calls() and self.record().get("pid"))
        process.kill()
        process.wait()
        self.addCleanup(self.kill_host)
        if also_host:
            self.kill_host()

    def kill_host(self):
        for call in self.calls():
            try:
                os.kill(call["pid"], signal.SIGKILL)
                while os.path.exists(f"/proc/{call['pid']}"):
                    time.sleep(0.01)
            except ProcessLookupError:
                pass
