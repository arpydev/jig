#!/usr/bin/env python3
"""Stage guard (PreToolUse, every tool): one session per stage of an implement run.

Once `stage.py advance` has marked this session's stage as over, block every tool except what
the handoff needs: reading and writing the run's handoff and friction log, running stage.py,
and offering the fresh session. It reads only implement's state files,
<runData>/runs/<ticket>-implement.json, never another skill's. runData comes from the project's
settings (resolve.py finds them).

While a session belongs to a run (its id is in the run's `sessions`), it also keeps the run's work
inside the stages: a message to another Claude session (SendMessage or send_message to a `local_`
id) is denied, since new work goes to a fresh session, never an old one; and a session start whose
brief names the run but not `stage.py start <ticket>` is denied, so a new session joins the run
through its stage, with its handoff, checks and retro.

In a stage `jig implement` runs in the background it denies any command that mentions a push or a new pull
request (policy.push_denial).

policy.py holds these rules, and stage.py asks it whose stage is over. claude_events.py reads the call
and prints the answer.

Runs on every tool call, so it stays cheap: no subprocess, not even to
find the main checkout. Never breaks a session: a repository without settings allows the call silently,
and any error allows it and leaves a line in <claude home>/guard-errors.log.
"""
import glob
import json
import os
import sys

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.realpath(__file__))]
import claude_events  # noqa: E402
import policy  # noqa: E402
import resolve  # noqa: E402

SUFFIX = "-implement.json"


def saved(folder, suffix):
    """(name, content) for each file in the folder ending in suffix; one that isn't JSON is noted and passed over."""
    found = []
    for path in glob.glob(os.path.join(glob.escape(folder), "*" + suffix)):
        try:
            with open(path) as f:
                found.append((os.path.basename(path)[:-len(suffix)], json.load(f)))
        except (OSError, ValueError) as error:
            claude_events.note("stage-guard", error, f"{os.path.basename(path)}: ")
    return found


def joined_run_data(session):
    """The run data folder of the run this session's marker names, or None. run-guard notes a marker it can't read."""
    try:
        with open(os.path.join(resolve.claude_home(), "run-sessions", f"{session}.json")) as f:
            return os.path.dirname(os.path.dirname(json.load(f)["run"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def in_background(session, run_data):
    """Whether `jig implement` runs this session's stage in the background, by its launch record. `jig advance` tells
    it the same way when it refuses --approved (in_background in src/launch/background.rs). The marker's run counts
    too, since a stage can work from a folder outside the project."""
    folders = {run_data, joined_run_data(session)} - {None}
    launches = [launch for folder in folders for _, launch in saved(os.path.join(folder, "launches"), ".json")]
    return any(launch.get("mode") == "background" and session == (launch.get("session") or launch.get("id"))
               for launch in launches if isinstance(launch, dict))


def judge(event, project):
    """The policy.Denial for this call, or None."""
    session, call = event["session_id"], claude_events.Call(event)
    run_data = resolve.run_data(project.root, project.settings) if project.root else None
    denial = policy.push_denial(call)
    if denial and in_background(session, run_data):
        return denial
    runs = os.path.join(run_data or "", "runs")
    if not run_data or not os.path.isdir(runs):
        return None
    return policy.stage_denial(call, session, runs, saved(runs, SUFFIX))


def main():
    event = claude_events.read()
    if not event.get("session_id"):
        return
    project = resolve.for_guard(event.get("cwd") or os.getcwd())
    reason = claude_events.refusal(event, "stage-guard", judge(event, project))
    claude_events.answer("PreToolUse", reason and "deny", reason, project.warning)


if __name__ == "__main__":
    claude_events.guarded("stage-guard", main, BaseException)
