#!/usr/bin/env python3
"""Run guard (PreToolUse and UserPromptSubmit): work in a workflow repository happens inside a run.

A repository with settings (resolve.py finds them) only takes code from a session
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

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.realpath(__file__))]
import resolve  # noqa: E402
try:
    import override
except Exception:
    override = None

STAGE = f"python3 {resolve.script('implement', 'stage.py')}"
DRIVE = f"python3 {resolve.script('implement-spec', 'drive.py')}"
WRITE_TOOLS = {"Write", "Edit", "NotebookEdit"}
GRILLS = {"grilling", "grill-with-docs"}
START_SESSION = "mcp__ccd_session__start_session"
SEND_TOOLS = {"SendMessage", "mcp__ccd_session_mgmt__send_message"}
ADHOC = re.compile(r"(?<![\w-])adhoc(?![\w-])", re.I)
COMMIT = re.compile(r"(?:^\s*|[;&|(]\s*|\bcd\s+(?P<cd>\S+)\s*&&\s*)git((?:\s+-[Cc]\s+\S+)*)\s+commit\b")


def marker_path(session):
    return os.path.join(resolve.claude_home(), "run-sessions", f"{session}.json")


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
        with open(os.path.join(resolve.claude_home(), "workflow-packs")) as f:
            repos += [os.path.expanduser(line.strip()) for line in f if line.strip()]
    except OSError:
        pass
    return {resolve.main_checkout(r) for r in repos} - {None}


def in_temp_folder_worktree(path):
    temp = os.path.realpath(tempfile.gettempdir())
    folder = os.path.realpath(path)
    while folder.startswith(temp + os.sep):
        if os.path.exists(os.path.join(folder, ".git")):
            return os.path.isfile(os.path.join(folder, ".git"))
        folder = os.path.dirname(folder)
    return False


def in_run_data(path, project):
    folder = resolve.run_data(project.root, project.settings)
    real = os.path.realpath(path)
    return bool(folder) and (real + os.sep).startswith(os.path.realpath(folder) + os.sep)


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


def on_prompt(data, session):
    prompt = data.get("prompt") or ""
    if override:
        override.record_prompt(session, prompt)
    if ADHOC.search(prompt):
        write_marker(session, adhoc=True)
    project = resolve.for_guard(data.get("cwd") or os.getcwd())
    keys = keys_in(prompt, project.settings)
    if keys:
        write_marker(session, keys=keys)
    return project.warning


def message_reason(tool_input):
    """Reason to deny a brief or message that tries to grant the developer's own words, or None."""
    if any(ADHOC.search(t) for t in texts(tool_input)):
        return ("run-guard: `adhoc` lifts the run gate only when the developer types it; a session brief or "
                "message can't grant it. Drop the word, and have the new session join a run with "
                f"`{STAGE} start <ticket>`, or ask the developer to type `adhoc` there themselves.")
    if override and any(override.requests(t) for t in texts(tool_input)):
        return ("run-guard: `override <guard>` lifts a deny only when the developer types it; a session brief or "
                "message can't grant it. Drop it, and ask the developer to type it in that session themselves.")
    return None


def on_tool(data, session):
    """(reason to deny the call, settings warning), each None when there is none."""
    tool, tool_input = data.get("tool_name", ""), data.get("tool_input") or {}
    cwd = data.get("cwd") or os.getcwd()
    if tool == START_SESSION or tool in SEND_TOOLS:
        return message_reason(tool_input), None
    marker = read_marker(session)
    if marker.get("run") or marker.get("adhoc"):
        return None, None
    keys = marker.get("keys", [])
    project = resolve.Project()

    def gate(what, rule):
        if override and override.lifted(data, "run-guard", rule):
            return None, project.warning
        return join_reason(what, keys) + (override.note("run-guard", rule) if override else ""), project.warning

    if tool in WRITE_TOOLS:
        path = os.path.join(cwd, os.path.expanduser(tool_input.get("file_path") or tool_input.get("notebook_path") or ""))
        project = resolve.for_guard(path)
        if project.root and project.root not in workflow_repos() and not (
                in_run_data(path, project) or in_temp_folder_worktree(path)):
            return gate("a code change", "code-change-needs-run")
    elif tool == "Bash":
        folder = commit_dir(tool_input.get("command", ""), cwd)
        project = resolve.for_guard(folder) if folder else project
        if project.root and project.root not in workflow_repos():
            return gate("a commit", "commit-needs-run")
    elif tool == "Skill" and tool_input.get("skill", "").split(":")[-1] in GRILLS:
        project = resolve.for_guard(cwd)
        keys = sorted(set(keys) | set(keys_in(str(tool_input.get("args") or ""), project.settings)))
        if keys:
            return gate(f"a grill on {keys[0]}", "grill-needs-run")
    return None, project.warning


def main():
    data = json.load(sys.stdin)
    session = data.get("session_id")
    if not session or not re.fullmatch(r"[A-Za-z0-9._-]+", session):
        return
    if data.get("hook_event_name") == "UserPromptSubmit" or "prompt" in data and "tool_name" not in data:
        resolve.answer("UserPromptSubmit", None, None, on_prompt(data, session))
    else:
        reason, warning = on_tool(data, session)
        resolve.answer("PreToolUse", reason and "deny", reason, warning)


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        pass
