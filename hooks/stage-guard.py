#!/usr/bin/env python3
"""Stage guard (PreToolUse, every tool): one session per stage of an implement run.

Once `stage.py advance` has marked this session's stage as over, block every tool except what
the handoff needs: reading and writing the run's handoff and friction log, running stage.py,
and offering the fresh session. It reads only implement's state files,
<runData>/runs/<ticket>-implement.json, never another skill's. runData comes from the settings
(.claude/workflow.json) in the main checkout of the repository the session runs in.

Runs on every tool call, so it stays cheap: no subprocess, and it reads git's files directly to
find the main checkout. Never breaks a session: any error, or a repository without settings,
means it allows the call silently.
"""
import glob
import json
import os
import sys

STAGE = "~/.claude/skills/implement/scripts/stage.py"
ALWAYS_ALLOWED = {
    "mcp__ccd_session__start_session",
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
    found = ended_run(runs, session)
    if not found:
        return
    ticket, state = found
    if allowed(data.get("tool_name", ""), data.get("tool_input") or {}, runs, ticket):
        return
    handoff = os.path.join(runs, f"{ticket}-handoff.md")
    reason = (
        f"stage-guard: this session's stage is over ({ticket} moves to the {state.get('phase')} phase in a fresh "
        f"session). Only the handoff is left: write {handoff}, run `python3 {STAGE} check {ticket}`, then offer "
        f"the fresh session with the brief it prints. If the developer says to stay in this session, run "
        f"`stage.py stay {ticket}`; never run it on your own."
    )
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
