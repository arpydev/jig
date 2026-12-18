#!/usr/bin/env python3
"""Stage guard (PreToolUse, every tool): one session per stage of an implement run.

Once `stage.py advance` has marked this session's stage as over, block every tool except what
the handoff needs: reading and writing the run's handoff and friction log, running stage.py,
and offering the fresh session. It reads only implement's state files,
<runData>/runs/<ticket>-implement.json, never another skill's. runData comes from the settings
(.claude/workflow.json) in the main checkout of the repository the session runs in.

While a session belongs to a run (its id is in the run's `sessions`), it also keeps the run's work
inside the stages: a message to another Claude session (SendMessage or send_message to a `local_`
id) is denied, since new work goes to a fresh session, never an old one; and a session start whose
brief names the run but not `stage.py start <ticket>` is denied, so a new session joins the run
through its stage, with its handoff, checks and retro.

Runs on every tool call, so it stays cheap: no subprocess, and it reads git's files directly to
find the main checkout. Never breaks a session: any error, or a repository without settings,
means it allows the call silently.
"""
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import override
except Exception:
    override = None

STAGE = "~/.claude/skills/implement/scripts/stage.py"
START_SESSION = "mcp__ccd_session__start_session"
SEND_TOOLS = {"SendMessage", "mcp__ccd_session_mgmt__send_message"}
ALWAYS_ALLOWED = {
    START_SESSION,
    "ToolSearch",
    "AskUserQuestion",
}


def main_checkout(cwd):
    folder = os.path.realpath(cwd)
    while True:
        dot_git = os.path.join(folder, ".git")
        if os.path.isdir(dot_git):
            return folder
        if os.path.isfile(dot_git):
            with open(dot_git) as f:
                gitdir = f.read().strip().removeprefix("gitdir:").strip()
            gitdir = os.path.join(folder, gitdir)
            common = os.path.join(gitdir, "commondir")
            if os.path.isfile(common):
                with open(common) as f:
                    gitdir = os.path.join(gitdir, f.read().strip())
            return os.path.dirname(os.path.realpath(gitdir))
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent


def runs_dir(cwd):
    root = main_checkout(cwd)
    if not root:
        return None
    path = os.path.join(root, ".claude", "workflow.json")
    if not os.path.isfile(path):
        return None
    with open(path) as f:
        run_data = json.load(f).get("runData")
    if not run_data:
        return None
    run_data = os.path.expanduser(run_data)
    return os.path.join(run_data if os.path.isabs(run_data) else os.path.join(root, run_data), "runs")


def ended_run(runs, session):
    for path in glob.glob(os.path.join(glob.escape(runs), "*-implement.json")):
        try:
            with open(path) as f:
                state = json.load(f)
        except (OSError, ValueError):
            continue
        if session in state.get("ended_sessions", []) and session not in state.get("stay", []):
            return os.path.basename(path)[:-len("-implement.json")], state
    return None


def member_run(runs, session):
    for path in glob.glob(os.path.join(glob.escape(runs), "*-implement.json")):
        try:
            with open(path) as f:
                state = json.load(f)
        except (OSError, ValueError):
            continue
        if session in state.get("sessions", []):
            return os.path.basename(path)[:-len("-implement.json")]
    return None


def texts(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from texts(value)
    elif isinstance(node, list):
        for item in node:
            yield from texts(item)


def run_rule(tool, tool_input, ticket):
    """Reason to deny a call that would take the run's work outside its stages, or None."""
    if tool in SEND_TOOLS:
        target = str(tool_input.get("to") or tool_input.get("session_id") or "")
        if target.startswith("local_"):
            return (f"stage-guard: {ticket} is an implement run, and its work goes to a fresh session through "
                    f"its stage, never to another session. For a scope change run `stage.py reopen {ticket} "
                    f"<phase>`; at a stage end, `stage.py advance`. Ask the developer here if you are blocked.")
    if tool == START_SESSION:
        brief = "\n".join(texts(tool_input))
        if ticket in brief and not re.search(rf"stage\.py\s+start\s+{re.escape(ticket)}\b", brief):
            return (f"stage-guard: this session brief names {ticket} but doesn't join its run. Use the brief "
                    f"`stage.py check {ticket}` prints, which starts with `stage.py start {ticket}`; for a scope "
                    f"change run `stage.py reopen {ticket} <phase>` first.")
    return None


def allowed(tool, tool_input, runs, ticket):
    if tool in ALWAYS_ALLOWED:
        return True
    if tool in ("Read", "Write", "Edit"):
        path = os.path.realpath(os.path.expanduser(tool_input.get("file_path", "")))
        own = {os.path.realpath(os.path.join(runs, f"{ticket}{suffix}")) for suffix in ("-handoff.md", ".md")}
        return path in own
    if tool == "Bash":
        return "implement/scripts/stage.py" in tool_input.get("command", "")
    return False


def main():
    data = json.load(sys.stdin)
    session = data.get("session_id")
    if not session:
        return
    runs = runs_dir(data.get("cwd") or os.getcwd())
    if not runs or not os.path.isdir(runs):
        return
    tool, tool_input = data.get("tool_name", ""), data.get("tool_input") or {}
    member = member_run(runs, session)
    if member:
        rule = run_rule(tool, tool_input, member)
        if rule:
            gate(data, rule, "work-stays-in-stages")
            return
    found = ended_run(runs, session)
    if not found:
        return
    ticket, state = found
    if allowed(tool, tool_input, runs, ticket):
        return
    handoff = os.path.join(runs, f"{ticket}-handoff.md")
    reason = (
        f"stage-guard: this session's stage is over ({ticket} moves to the {state.get('phase')} phase in a fresh "
        f"session). Only the handoff is left: write {handoff}, run `python3 {STAGE} check {ticket}`, then offer "
        f"the fresh session with the brief it prints. If the developer says to stay in this session, run "
        f"`stage.py stay {ticket}`; never run it on your own."
    )
    gate(data, reason, "stage-over")


def gate(data, reason, rule):
    if override and override.lifted(data, "stage-guard", rule):
        return
    deny(reason + (override.note("stage-guard", rule) if override else ""))


def deny(reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason,
    }}))


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        pass
