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

policy.py holds these rules. claude_events.py reads the call and prints the answer. This file gathers
what the rules need to know about the session and the place.

On UserPromptSubmit it only records: the `adhoc` word, any `override <guard>` (for every guard), and
ticket keys for the deny message.
Never breaks a session: any error allows the call and leaves a line in <claude home>/guard-errors.log.
"""
import json
import os
import re
import sys
import tempfile

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.realpath(__file__))]
import claude_events  # noqa: E402
import policy  # noqa: E402
import resolve  # noqa: E402
try:
    import override
except Exception:
    override = None


def marker_path(session):
    return os.path.join(resolve.claude_home(), "run-sessions", f"{session}.json")


def read_marker(session):
    try:
        with open(marker_path(session)) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        claude_events.note("run-guard", error, f"{session}.json: ")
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


def on_prompt(event, session):
    prompt = event.get("prompt") or ""
    if override:
        override.record_prompt(session, prompt)
    if policy.ADHOC.search(prompt):
        write_marker(session, adhoc=True)
    project = resolve.for_guard(event.get("cwd") or os.getcwd())
    keys = keys_in(prompt, project.settings)
    if keys:
        write_marker(session, keys=keys)
    return project.warning


def place(project, changed=None):
    """The policy.Place of a commit in the project, or of a change to the file changed."""
    if not project.root:
        return policy.Place()
    where = policy.Place(in_project=True, exempt=project.root in workflow_repos())
    if changed is None:
        return where
    return where._replace(run_data=in_run_data(changed, project), scratch=in_temp_folder_worktree(changed))


def judge(call, keys):
    """(policy.Denial, settings warning) for a session that has joined no run, each None when there is none."""
    if call.changes:
        project = resolve.for_guard(call.changes)
        return policy.change_denial(place(project, call.changes), keys), project.warning
    if call.commits_in:
        projects = [resolve.for_guard(folder) for folder in call.commits_in]
        denials = [policy.commit_denial(place(project), keys) for project in projects]
        return next(filter(None, denials), None), next((p.warning for p in projects if p.warning), None)
    if call.grill is not None:
        project = resolve.for_guard(call.folder)
        return policy.grill_denial(sorted({*keys, *keys_in(call.grill, project.settings)})), project.warning
    return None, None


def on_tool(event, session):
    """(reason to deny the call, settings warning), each None when there is none."""
    call = claude_events.Call(event)
    if call.words is not None:
        asks_override = bool(override) and any(override.requests(text) for text in call.words)
        return claude_events.refusal(event, "run-guard", policy.message_denial(call.words, asks_override)), None
    marker = read_marker(session)
    if policy.joined(marker):
        return None, None
    denial, warning = judge(call, marker.get("keys", []))
    return claude_events.refusal(event, "run-guard", denial), warning


def main():
    event = claude_events.read()
    session = event.get("session_id")
    if not session or not re.fullmatch(r"[A-Za-z0-9._-]+", session):
        return
    if claude_events.is_prompt(event):
        claude_events.answer("UserPromptSubmit", None, None, on_prompt(event, session))
    else:
        reason, warning = on_tool(event, session)
        claude_events.answer("PreToolUse", reason and "deny", reason, warning)


if __name__ == "__main__":
    claude_events.guarded("run-guard", main, BaseException)
