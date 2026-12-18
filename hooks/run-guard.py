#!/usr/bin/env python3
"""Run guard (PreToolUse and UserPromptSubmit): work in a workflow repository happens inside a run.

A repository with settings (.claude/workflow.json in its main checkout) only takes code from a session
that has joined a run: `stage.py start <ticket>` (implement, one ticket) or `drive.py` (implement-spec,
a spec). Both write the session's marker, <claude home>/run-sessions/<session>.json, and the marker,
not the target repository's run data, is what counts, so a run that crosses repositories is never
stuck. Until a session has one, it denies:
- Write, Edit and NotebookEdit to a file inside such a repository (its run data, and linked worktrees
  under the system temp folder such as review checkouts, excepted);
- `git commit` in such a repository;
- loading the `grilling` or `grill-with-docs` skill about a ticket (a key matching tracker.keyPattern
  in the developer's prompts or the skill's args), since a grill on a ticket is stage A of its run.

The core and installed packs (<claude home>/workflow-packs) are exempt: their edits are the workflow's
own, such as a retro's approved fixes, not a ticket's code.

The escape hatch is the developer's own word: a prompt containing `adhoc` marks the session as ad hoc
work and lifts the gate; `override run-guard <reason>` lifts one deny (override.py). Only a prompt the
developer types can grant either, so a session brief or a message to another session that contains
`adhoc` or `override <guard>` is denied.

On UserPromptSubmit it only records: the `adhoc` word, any `override <guard>` (for every guard), and
ticket keys for the deny message.
Never breaks a session: any error means it allows the call silently.
"""
import json
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import override
except Exception:
    override = None

STAGE = "python3 ~/.claude/skills/implement/scripts/stage.py"
DRIVE = "python3 ~/.claude/skills/implement-spec/scripts/drive.py"
WRITE_TOOLS = {"Write", "Edit", "NotebookEdit"}
GRILLS = {"grilling", "grill-with-docs"}
START_SESSION = "mcp__ccd_session__start_session"
SEND_TOOLS = {"SendMessage", "mcp__ccd_session_mgmt__send_message"}
ADHOC = re.compile(r"(?<![\w-])adhoc(?![\w-])", re.I)
COMMIT = re.compile(r"(?:^\s*|[;&|(]\s*|\bcd\s+(?P<cd>\S+)\s*&&\s*)git((?:\s+-[Cc]\s+\S+)*)\s+commit\b")


def claude_home():
    return os.environ.get("CLAUDE_HOME") or os.path.expanduser("~/.claude")


def marker_path(session):
    return os.path.join(claude_home(), "run-sessions", f"{session}.json")


def read_marker(session):
    try:
        with open(marker_path(session)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_marker(session, **fields):
    marker = read_marker(session)
    if "keys" in fields:
        fields["keys"] = sorted(set(marker.get("keys", [])) | set(fields["keys"]))
    marker.update(fields)
    path = marker_path(session)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(marker, f)
    os.replace(tmp, path)


def main_checkout(path):
    folder = os.path.realpath(path)
    while not os.path.isdir(folder):
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent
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


def workflow_repos():
    """Main checkouts of the core and installed packs: the workflow's own repositories, whose edits
    (a retro's approved fixes, say) don't belong to a ticket's run."""
    core = os.environ.get("WORKFLOW_CORE") or os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    repos = [core]
    try:
        with open(os.path.join(claude_home(), "workflow-packs")) as f:
            repos += [os.path.expanduser(line.strip()) for line in f if line.strip()]
    except OSError:
        pass
    return {main_checkout(r) for r in repos} - {None}


def in_temp_folder_worktree(path):
    temp = os.path.realpath(tempfile.gettempdir())
    folder = os.path.realpath(path)
    while folder.startswith(temp + os.sep):
        if os.path.exists(os.path.join(folder, ".git")):
            return os.path.isfile(os.path.join(folder, ".git"))
        folder = os.path.dirname(folder)
    return False


def settings(path):
    """(main checkout, settings) of the workflow repository holding path, or (None, None)."""
    root = main_checkout(path)
    if not root:
        return None, None
    file = os.path.join(root, ".claude", "workflow.json")
    if not os.path.isfile(file):
        return None, None
    with open(file) as f:
        return root, json.load(f)


def run_data(root, s):
    data = s.get("runData")
    if not data:
        return None
    data = os.path.expanduser(data)
    return os.path.realpath(data if os.path.isabs(data) else os.path.join(root, data))


def keys_in(text, s):
    pattern = ((s or {}).get("tracker") or {}).get("keyPattern")
    return sorted(set(re.findall(rf"\b(?:{pattern})\b", text))) if pattern else []


def texts(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from texts(value)
    elif isinstance(node, list):
        for item in node:
            yield from texts(item)


def commit_dir(command, cwd):
    """The folder a `git commit` in command runs in, or None when there is none."""
    m = COMMIT.search(command)
    if not m:
        return None
    folder = cwd
    if m.group("cd"):
        folder = os.path.join(folder, os.path.expanduser(m.group("cd").strip("'\"")))
    for flag in re.finditer(r"-C\s+(\S+)", m.group(2) or ""):
        folder = os.path.join(folder, os.path.expanduser(flag.group(1).strip("'\"")))
    return folder


def join_reason(what, keys):
    if keys:
        how = (f"run `{STAGE} start {keys[0]}` first (one ticket), or `{DRIVE}` for a spec, so its stages, "
               f"checks and retro apply")
    else:
        how = (f"ask the developer which ticket this is and run `{STAGE} start <ticket>` (or `{DRIVE}` for a "
               f"spec); work without a ticket names the run in a few words")
    return (f"run-guard: {what} in a workflow repository needs a run, and this session hasn't joined one: "
            f"{how}. For ad hoc work, ask the developer to type `adhoc` in their next message; never write the "
            f"marker yourself.")


def deny(reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason,
    }}))


def on_prompt(data, session):
    prompt = data.get("prompt") or ""
    if override:
        override.record_prompt(session, prompt)
    if ADHOC.search(prompt):
        write_marker(session, adhoc=True)
    _, s = settings(data.get("cwd") or os.getcwd())
    keys = keys_in(prompt, s)
    if keys:
        write_marker(session, keys=keys)


def on_tool(data, session):
    tool, tool_input = data.get("tool_name", ""), data.get("tool_input") or {}
    cwd = data.get("cwd") or os.getcwd()
    if tool == START_SESSION or tool in SEND_TOOLS:
        if any(ADHOC.search(t) for t in texts(tool_input)):
            deny("run-guard: `adhoc` lifts the run gate only when the developer types it; a session brief or "
                 "message can't grant it. Drop the word, and have the new session join a run with "
                 f"`{STAGE} start <ticket>`, or ask the developer to type `adhoc` there themselves.")
        elif override and any(override.requests(t) for t in texts(tool_input)):
            deny("run-guard: `override <guard>` lifts a deny only when the developer types it; a session brief or "
                 "message can't grant it. Drop it, and ask the developer to type it in that session themselves.")
        return
    marker = read_marker(session)
    if marker.get("run") or marker.get("adhoc"):
        return
    keys = marker.get("keys", [])

    def gate(what, rule):
        if override and override.lifted(data, "run-guard", rule):
            return
        deny(join_reason(what, keys) + (override.note("run-guard", rule) if override else ""))

    if tool in WRITE_TOOLS:
        path = os.path.join(cwd, os.path.expanduser(tool_input.get("file_path") or tool_input.get("notebook_path") or ""))
        root, s = settings(path)
        if not root or root in workflow_repos():
            return
        data_dir = run_data(root, s)
        real = os.path.realpath(path)
        if data_dir and (real == data_dir or real.startswith(data_dir + os.sep)) or in_temp_folder_worktree(path):
            return
        gate("a code change", "code-change-needs-run")
    elif tool == "Bash":
        folder = commit_dir(tool_input.get("command", ""), cwd)
        root = settings(folder)[0] if folder else None
        if root and root not in workflow_repos():
            gate("a commit", "commit-needs-run")
    elif tool == "Skill" and tool_input.get("skill", "").split(":")[-1] in GRILLS:
        keys = sorted(set(keys) | set(keys_in(str(tool_input.get("args") or ""), settings(cwd)[1])))
        if keys:
            gate(f"a grill on {keys[0]}", "grill-needs-run")


def main():
    data = json.load(sys.stdin)
    session = data.get("session_id")
    if not session or not re.fullmatch(r"[A-Za-z0-9._-]+", session):
        return
    if data.get("hook_event_name") == "UserPromptSubmit" or "prompt" in data and "tool_name" not in data:
        on_prompt(data, session)
    else:
        on_tool(data, session)


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        pass
