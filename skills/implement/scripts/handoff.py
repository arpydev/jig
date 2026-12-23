"""What a stage leaves for the next one: the saved criteria and work done, and the checks before it may end.

The `jig` program checks the handoff and says where each part of the next brief comes from; this adds what only a
stage end knows (the phase it hands over to, and whether the file is newer than the last one). Imported by stage.py;
not run on its own.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
REFERENCES = os.path.join(os.path.dirname(HERE), "references")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "implement-spec", "scripts"))
import jig  # noqa: E402
import policy  # noqa: E402
sys.path.insert(0, HERE)
from worktree import fail  # noqa: E402

HANDOFF_TEMPLATE = os.path.join(REFERENCES, "handoff.md")


def record(run, session, key, value, says):
    state = run.load()
    if policy.stage_over(state, session):
        fail("this session's stage is over; carry on in a fresh session")
    state[key] = value(state.get(key))
    run.save(state)
    print(f"{run.spec}: {says}")


def cmd_criteria(run, session, path):
    try:
        with open(path) as f:
            text = f.read().strip()
    except (OSError, UnicodeDecodeError) as e:
        fail(f"can't read {path}: {e}")
    if not text:
        fail(f"{path} is empty")
    record(run, session, "criteria", lambda _: text, f"saved the agreed criteria from {path}")


def cmd_done(run, session, text):
    record(run, session, "done", lambda old: [*(old or []), text], f"added to what is done: {text}")


def unrecorded(run, phase):
    """What an earlier stage has settled by now and the handoff alone holds, or nothing does; or why <phase> has no
    brief. A run from before #128 has them in its last handoff, which the next one overwrites."""
    r = jig.call(run.repo, None, "brief", run.spec, phase, "--json", *run.size)
    if r.returncode:
        return [r.stderr.strip()]
    shown = json.loads(r.stdout)
    kept = {s["part"] for s in shown["sources"] if os.path.basename(s["path"]) != os.path.basename(run.handoff)}
    settled = {"criteria": ("A", f"the agreed criteria aren't saved: run `stage.py criteria {run.spec} <file>`"),
               "plan": ("A", f"the plan's Changes table isn't in {run.file('plan.md')}: write it from the template in "
                             f"{os.path.join(REFERENCES, 'plan.md')}"),
               "done": ("B", f"nothing is saved as done: run `stage.py done {run.spec} \"<layer or criterion, and "
                             "what passed>\"`")}
    return [says for part, (settled_in, says) in settled.items() if part not in kept and shown["stage"] > settled_in]


def handoff_file_problems(run):
    r = jig.call(run.repo, None, "brief", run.spec, "--check-handoff")
    if r.returncode == 0:
        return []
    return re.findall(r"^- (.+)$", r.stderr, flags=re.M) or [r.stderr.strip()]


def handoff_problems(run, phase, since=None):
    """What stops the run from handing over to <phase>; empty when it is ready.
    <since> is the handoff's time at the last stage end: a handoff no newer is the old one."""
    problems = handoff_file_problems(run) + unrecorded(run, phase)
    if not os.path.exists(run.handoff):
        return problems
    with open(run.handoff, encoding="utf-8", errors="ignore") as f:
        first = f.readline()
    if f"next is {phase}" not in first:
        problems.append(f"the first line must say 'next is {phase}'")
    if since is not None and os.path.getmtime(run.handoff) <= since:
        problems.append("it is the last stage's handoff; overwrite it for this one")
    return problems


def require_handoff(run, state, phase, why):
    """Refuse to end the session until the handoff for <phase> is written, then note its time.
    The write happens before the session locks, so a session that can't write it isn't stuck."""
    problems = handoff_problems(run, phase, state.get("handoff_time"))
    if problems:
        fail(f"{why}, so write the handoff before this session ends:\n"
             f"1. Overwrite {run.handoff} from the template in {HANDOFF_TEMPLATE}; the first line says "
             f"'next is {phase}', and it holds only decisions and open questions.\n"
             f"2. Save what else is listed below, then rerun this command.\n"
             f"If writing it is blocked, this session can't write the run data: tell the developer, and see "
             f"runData in setup-workflow's references/settings.md.\nNot ready yet:\n- " + "\n- ".join(problems))
    state["handoff_time"] = os.path.getmtime(run.handoff)
