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


def ticket_runs(runs):
    """(ticket, state) for each ticket run in the folder; a state file that isn't JSON is noted and passed over."""
    found = []
    for path in glob.glob(os.path.join(glob.escape(runs), "*" + SUFFIX)):
        try:
            with open(path) as f:
                found.append((os.path.basename(path)[:-len(SUFFIX)], json.load(f)))
        except (OSError, ValueError) as error:
            claude_events.note("stage-guard", error, f"{os.path.basename(path)}: ")
    return found


def judge(event, project):
    """The policy.Denial for this call, or None."""
    run_data = project.root and resolve.run_data(project.root, project.settings)
    runs = os.path.join(run_data or "", "runs")
    if not run_data or not os.path.isdir(runs):
        return None
    return policy.stage_denial(claude_events.Call(event), event["session_id"], runs, ticket_runs(runs))


def main():
    event = claude_events.read()
    if not event.get("session_id"):
        return
    project = resolve.for_guard(event.get("cwd") or os.getcwd())
    reason = claude_events.refusal(event, "stage-guard", judge(event, project))
    claude_events.answer("PreToolUse", reason and "deny", reason, project.warning)


if __name__ == "__main__":
    claude_events.guarded("stage-guard", main, BaseException)
