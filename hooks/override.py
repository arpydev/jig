"""The developer's way past a guard's deny: `override <guard> <reason>` typed in a prompt.

Every guard that denies offers it, so no rule can corner a run. A prompt containing
`override <guard> <reason>` (one per line) records a pending override in the session's marker,
<claude home>/run-sessions/<session>.json, under `overrides`. The guard's next deny is lifted once and
the use is appended to the overrides log (~/.jig/runs/overrides.jsonl; JIG_OVERRIDES_LOG overrides it)
as {guard, rule, command, date, reason, session}. Only a prompt the developer types counts: run-guard
denies a session brief or a message to another session that contains `override <guard>`.

A rule overridden again and again is evidence the rule or its script should change: retro's
overrides.py report flags it, and a guard's deny message says when its rule already has two uses.

Scripts that refuse (stage.py, drive.py) log their own reason flags here with log().

Not overridable: outbound-guard's patient-data check (rule nhs-number), since no reason justifies sending patient data.

Imported by the core's and packs' hooks, which run with `python3 -I`: each adds its own folder
(dirname of abspath, so the link in ~/.claude/hooks finds this file beside it) to sys.path first. A
hook that can't import this module keeps its deny.
"""
import contextlib
import fcntl
import json
import os
import re
from datetime import datetime, timezone

PROTECTED = {"nhs-number"}
REQUEST = re.compile(r"(?<![\w-])override[ \t]+`?([a-z][a-z0-9]*(?:-[a-z0-9]+)+)`?(?![\w-])(?:[ \t]+([^\n]*))?", re.I)
REPEAT_AT = 2


def claude_home():
    return os.environ.get("CLAUDE_HOME") or os.path.expanduser("~/.claude")


def log_path():
    return os.environ.get("JIG_OVERRIDES_LOG") or os.path.expanduser("~/.jig/runs/overrides.jsonl")


def marker_path(session):
    return os.path.join(claude_home(), "run-sessions", f"{session}.json")


def _valid(session):
    return bool(session) and re.fullmatch(r"[A-Za-z0-9._-]+", session) is not None


def _read(session):
    try:
        with open(marker_path(session)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _write(session, marker):
    path = marker_path(session)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(marker, f)
    os.replace(tmp, path)


@contextlib.contextmanager
def _locked(session):
    """Hold the marker's one lock, <marker>.lock. src/runs/session.rs takes the same one."""
    path = marker_path(session) + ".lock"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def update(session, change):
    """Change the session's marker: change(marker) edits it in place under the lock. Every writer comes this way."""
    with _locked(session):
        marker = _read(session)
        change(marker)
        _write(session, marker)


def requests(text):
    """[(guard, reason)] for each `override <guard> <reason>` in text."""
    return [(m.group(1).lower(), (m.group(2) or "").strip()) for m in REQUEST.finditer(text or "")]


def record_prompt(session, prompt):
    """Store each override the developer typed; called on UserPromptSubmit."""
    found = [(g, r) for g, r in requests(prompt) if g not in PROTECTED]
    if not found or not _valid(session):
        return
    typed = [{"guard": g, "reason": r} for g, r in found]
    update(session, lambda marker: marker.update(overrides=marker.get("overrides", []) + typed))


def log(guard, rule, command, reason, session=None):
    path = log_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    entry = {"guard": guard, "rule": rule, "command": (command or "")[:300],
             "date": datetime.now(timezone.utc).isoformat(timespec="seconds"), "reason": reason, "session": session}
    with open(path, "a") as f:
        f.write(json.dumps(entry) + "\n")


def entries():
    try:
        with open(log_path()) as f:
            return [json.loads(line) for line in f if line.strip()]
    except (OSError, ValueError):
        return []


def uses(guard, rule):
    return sum(1 for e in entries() if e.get("guard") == guard and e.get("rule") == rule)


def command_of(data):
    tool_input = data.get("tool_input") or {}
    return str(tool_input.get("command") or tool_input.get("file_path") or data.get("tool_name") or "")


def pending(session, guard):
    """True while a typed `override <guard>` waits in this session; spends nothing."""
    return _valid(session) and any(entry.get("guard") == guard for entry in _read(session).get("overrides", []))


def lifted(data, guard, rule):
    """True, once, when the developer typed `override <guard>` in this session; logs the use."""
    if guard in PROTECTED or rule in PROTECTED:
        return False
    session = data.get("session_id")
    if not pending(session, guard):
        return False
    with _locked(session):
        marker = _read(session)
        waiting = marker.get("overrides", [])
        spent = next((i for i, entry in enumerate(waiting) if entry.get("guard") == guard), None)
        if spent is None:
            return False
        entry = waiting.pop(spent)
        _write(session, marker)
    log(guard, rule, command_of(data), entry.get("reason") or "(no reason given)", session)
    return True


def note(guard, rule):
    """The sentence every overridable deny ends with."""
    if guard in PROTECTED or rule in PROTECTED:
        return ""
    text = (f" If this rule is wrong here, ask the developer to type `override {guard} <reason>` in their next "
            "message; it lifts this deny once and logs the reason. Never write it in a brief or message yourself.")
    count = uses(guard, rule)
    if count >= REPEAT_AT:
        text += f" This rule ({guard}: {rule}) has been overridden {count} times already: say so, it may need changing."
    return text
