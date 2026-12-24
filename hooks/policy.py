"""What a session may do in and around a run: decided from facts, never from a host's event.

The run and stage guards ask before a tool call; stage.py asks before a command. Both get the same answer.
Nothing here prints, reads a file, starts a process or knows a tool's name. A guard gathers the facts, and
claude_events.Call lists the ones a call can have.
"""
import os
import re
import shlex
from collections import namedtuple

import resolve

ADHOC = re.compile(r"(?<![\w-])adhoc(?![\w-])", re.I)
PUSH_FLAGS = {"-u", "--set-upstream", "--force-with-lease"}
ENDS_A_COMMAND = (";", "|", "&&", "\n")
SENDS_OUT = ({"git", "push"}, {"gh", "pr", "create"}, {"gh", "pr", "new"})

Denial = namedtuple("Denial", "rule reason")
Denial.__doc__ = "Why a call is denied. rule is what an override is logged under; None means no override lifts it."

Place = namedtuple("Place", "in_project exempt run_data scratch", defaults=(False,) * 4)
Place.__doc__ = """Where a change lands: in_project, a repository with settings; exempt, the core or a pack;
run_data, the project's run data; scratch, a linked worktree under the temp folder."""


def stage_over(state, session):
    """True once this session's stage of a ticket run has ended, unless the developer said to stay."""
    return session in state.get("ended_sessions", []) and session not in state.get("stay", [])


def joined(marker):
    """True when a session's marker says it is in a run, or the developer called its work ad hoc."""
    return bool(marker.get("run") or marker.get("adhoc"))


def push_denial(call):
    """The Denial for a command that mentions a push or a new pull request, for a stage that `jig implement` runs in
    the background. It goes by the words alone, so a new way of writing one is caught too, at the price of a few
    harmless commands. It stops a mistake or a habit; it is no sandbox, since a script file can still push."""
    said = set(re.findall(r"\w+", call.command))
    if not any(said.issuperset(words) for words in SENDS_OUT):
        return None
    return Denial(None, (
        "this stage runs in the background, where nobody can say yes to a push or a pull request, so a command "
        "that mentions `git` and `push`, or `gh pr create`, is refused however it is written. Finish the stage "
        "without it: the session the ticket was started in makes the push and the pull request after the "
        "developer's yes. If this command does neither, write it without those words, such as a commit message "
        "in a file (`git commit -F <file>`)."))


def stage_denial(call, session, runs, states):
    """The Denial for a call by session, or None. states has (ticket, state) for each ticket run in runs."""
    member = next((ticket for ticket, state in states if session in state.get("sessions", [])), None)
    denial = member and _leaves_the_stages(call, member)
    if denial:
        return denial
    over = next(((ticket, state) for ticket, state in states if stage_over(state, session)), None)
    if not over or _hands_over(call, runs, over[0]):
        return None
    ticket, state = over
    return Denial("stage-over", (
        f"this session's stage is over ({ticket} moves to the {state.get('phase')} phase in a fresh "
        f"session). Only the handoff is left: write {os.path.join(runs, f'{ticket}-handoff.md')}, run "
        f"`~/.jig/bin/jig advance {ticket} --check`, then offer "
        f"the fresh session with the brief it prints. `jig implement {ticket}` carries the run on from here; it, "
        f"`jig advance`, `git push` and `gh pr create` are allowed too, each as a command on its own with "
        f"those words unquoted. If the developer says to stay in this session, run "
        f"`stage.py stay {ticket}`; never run it on your own."))


def _leaves_the_stages(call, ticket):
    if call.messages_session:
        return Denial("work-stays-in-stages", (
            f"{ticket} is an implement run, and its work goes to a fresh session through "
            f"its stage, never to another session. For a scope change run `~/.jig/bin/jig advance {ticket} "
            f"<phase> --reopen`; at a stage end, `~/.jig/bin/jig advance {ticket} <phase>`. Ask the developer here "
            f"if you are blocked."))
    if call.brief and ticket in call.brief and not _joins(call.brief, ticket):
        return Denial("work-stays-in-stages", (
            f"this session brief names {ticket} but doesn't join its run. Use the brief "
            f"`~/.jig/bin/jig advance {ticket} --check` prints, which starts with `stage.py start {ticket}`; for a "
            f"scope change run `~/.jig/bin/jig advance {ticket} <phase> --reopen` first."))
    return None


def _joins(brief, ticket):
    return re.search(rf"stage\.py['\"]?\s+start\s+{re.escape(ticket)}\b", brief)


def _hands_over(call, runs, ticket):
    own = {os.path.realpath(os.path.join(runs, ticket + suffix)) for suffix in ("-handoff.md", ".md")}
    return call.offers_session or call.runs_stage or call.opens in own or _carries_on(call.runs_alone or [])


def _carries_on(written):
    """True for the one command written is, when it carries the run on or sends its work out: `jig implement`,
    `jig advance`, `git push` or `gh pr create`. outbound-guard must ask about all it lets out, so it refuses what
    that guard misses: a quote in or around `git`, `-C`, `push`, `gh`, `pr` or `create`, and a push from a folder
    with a sign in its name that ends a command. src/policy follows the same rule."""
    words = ["".join(shlex.split(word)) for word in written]
    if written[:1] == ["git"]:
        folder = "".join(words[2:3]) if written[1:2] == ["-C"] else ""
        verb = 3 if folder and not any(sign in folder for sign in ENDS_A_COMMAND) else 1
        return written[verb:verb + 1] == ["push"] and all(
            arg in PUSH_FLAGS or arg[0:1] != "-" for arg in words[verb + 1:])
    if written[:1] == ["gh"]:
        return written[1:3] == ["pr", "create"]
    return os.path.basename("".join(words[:1])) == "jig" and words[1:2] in (["implement"], ["advance"])


def change_denial(place, keys):
    """The Denial for changing a file at place, by a session that has joined no run; keys are its tickets."""
    if place.in_project and not (place.exempt or place.run_data or place.scratch):
        return _needs_run("a code change", "code-change-needs-run", keys)
    return None


def commit_denial(place, keys):
    """The Denial for a commit at place, by a session that has joined no run."""
    if place.in_project and not place.exempt:
        return _needs_run("a commit", "commit-needs-run", keys)
    return None


def grill_denial(keys):
    """The Denial for a grill by a session that has joined no run: a grill on a ticket is its run's first stage."""
    return _needs_run(f"a grill on {keys[0]}", "grill-needs-run", keys) if keys else None


def _needs_run(what, rule, keys):
    stage = f"python3 {resolve.script('implement', 'stage.py')}"
    drive = f"python3 {resolve.script('implement-spec', 'drive.py')}"
    if keys:
        how = (f"run `{stage} start {keys[0]}` first (one ticket), or `{drive} join <spec>` for a spec "
               f"(`start` for a new run), so its stages, "
               f"checks and retro apply")
    else:
        how = (f"ask the developer which ticket this is and run `{stage} start <ticket>` (or `{drive} join "
               f"<spec>` for a spec); work without a ticket names the run in a few words")
    return Denial(rule, (
        f"{what} in a workflow repository needs a run, and this session hasn't joined one: "
        f"{how}. For ad hoc work, ask the developer to type `adhoc` in their next message; never write the "
        f"marker yourself."))


def message_denial(words, asks_override):
    """The Denial for a brief or message that tries to grant what only the developer's typed words can."""
    if any(ADHOC.search(text) for text in words):
        return Denial(None, (
            "`adhoc` lifts the run gate only when the developer types it; a session brief or "
            "message can't grant it. Drop the word, and have the new session join a run with "
            f"`python3 {resolve.script('implement', 'stage.py')} start <ticket>`, or ask the developer to type "
            "`adhoc` there themselves."))
    if asks_override:
        return Denial(None, (
            "`override <guard>` lifts a deny only when the developer types it; a session brief or "
            "message can't grant it. Drop it, and ask the developer to type it in that session themselves."))
    return None
