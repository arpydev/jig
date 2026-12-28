#!/usr/bin/env python3
"""A session's tokens and timing, saved in its run's state when a stage ends, so later readers need no transcript.

stage.py (finish) and drive.py (done) call save() once the stage has ended. timing.py and cost.py
read the result back through agents_of(), which reads the transcript of any session with nothing saved.

The state's optional "stats" holds one entry per session, covering the session and its subagents from its start;
a later stage end replaces it. An entry has "until", the time of the session's last record when it was read, and
"agents", each with what timing.py works out for it, its tokens also by `model`. An agent's
calls are one string, to keep the state small:
`<index in labels>:<start>:<length>`, with `b` after a background call's length and `:<call id>` for a call that
marked a step or started a subagent. Times are in milliseconds, a call's start counted from the agent's. Labels
are tool and script names; no prompt, command or result is saved.

The transcripts are read in a process of their own, with a time limit and without the run's lock:
  stage_stats.py <session id> [<another session of the run> ...]   print the first session's entry as JSON
Nothing that goes wrong here stops a stage: save() prints one warning, and the retro uses the transcript.
"""
import contextlib
import fcntl
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from functools import partial

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import lookups  # noqa: E402
import rollout  # noqa: E402

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
SECONDS_TO_READ = 30
TOKENS = ("cache_read", "cache_write", "output", "calls", "first", "peak", "carried")


def millis(at):
    return round((at - EPOCH) / timedelta(milliseconds=1))


def moment(count):
    return EPOCH + timedelta(milliseconds=count)


def read_state(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@contextlib.contextmanager
def locked(state_path):
    """The run's lock, which drive.py and `jig` hold while they change a spec run's state."""
    with open(re.sub(r"-(state|implement)\.json$", "-state.lock", state_path), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def replace(state_path, state):
    with open(state_path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    os.replace(state_path + ".tmp", state_path)


def keep_stats(state_path, state, writer=None):
    """Save a state its caller read earlier, with the stats saved since. Exits, saving nothing, when another
    session has taken the run over from `writer`, or `writer` has freed it, since."""
    with locked(state_path):
        if os.path.exists(state_path):
            saved = read_state(state_path)
            if writer in saved.get("taken_over", []):
                sys.exit("another session took over this run while this command ran, so nothing was saved")
            if writer in saved.get("freed", []):
                sys.exit("this session freed the run while this command ran, so nothing was saved")
            state.update({"stats": saved["stats"]} if saved.get("stats") else {})
        replace(state_path, state)


def save(state_path, session, seconds=SECONDS_TO_READ):
    """Save the session's stats in its run's state, or print one warning."""
    sys.stdout.flush()
    try:
        if not session:
            raise ValueError("no session id")
        others = [s for s in read_state(state_path)["sessions"] if s != session]
        entry = read_apart(session, others, seconds)
        with locked(state_path):
            state = read_state(state_path)
            state.setdefault("stats", {})[session] = entry
            replace(state_path, state)
    except Exception as e:
        why = " ".join(str(e).split()) or type(e).__name__
        print(f"warning: this stage end saved no stats for session {session}: {why}. The stage has ended; the retro "
              "uses the transcript, or what an earlier stage end saved.", file=sys.stderr)


def read_apart(session, others, seconds):
    try:
        r = subprocess.run([sys.executable, "-I", os.path.realpath(__file__), session, *others],
                           capture_output=True, text=True, timeout=seconds)
    except subprocess.TimeoutExpired:
        raise ValueError(f"reading its transcript took over {seconds} seconds") from None
    if r.returncode:
        raise ValueError((r.stderr.strip().splitlines() or [f"the reader stopped with {r.returncode}"])[-1])
    return json.loads(r.stdout)


def encoded_agent(agent, kept):
    labels, calls = [], []
    start = min((c["start"] for c in agent["calls"]), default=EPOCH)
    for c in agent["calls"]:
        label = [c["lane"], c["label"]]
        if label not in labels:
            labels.append(label)
        length = millis(c["end"]) - millis(c["start"])
        calls.append(f"{labels.index(label)}:{millis(c['start']) - millis(start)}:{length}"
                     + ("b" if c["background"] else "") + (f":{c['id']}" if c["id"] in kept else ""))
    return {"id": agent["id"], "name": agent["name"], "main": agent["main"], "parent": agent["parent"],
            "tokens": {key: agent["tokens"][key] for key in TOKENS}, "model": agent["model"], "start": millis(start), "labels": labels,
            "calls": " ".join(calls), "steps": agent["steps"], "messages": [millis(at) for at in agent["messages"] if at]}


def encoded(agents):
    kept = {step for a in agents for step in a["steps"]} | {a["parent"] for a in agents if a["parent"]}
    return {"until": millis(agents[0]["last"]), "agents": [encoded_agent(a, kept) for a in agents]}


def decoded_call(text, agent):
    index, start, length, *call_id = text.split(":", 3)
    lane, label = agent["labels"][int(index)]
    begun = moment(agent["start"] + int(start))
    lasted = timedelta(milliseconds=int(length.removesuffix("b")))
    return {"lane": lane, "label": label, "start": begun, "end": begun + lasted, "seconds": lasted.total_seconds(),
            "background": length.endswith("b"), "id": call_id[0] if call_id else None}


def decoded(session, entry):
    until = moment(entry["until"])
    agents = [{**{key: a[key] for key in ("id", "name", "main", "parent", "steps")},
               "tokens": {key: a["tokens"][key] for key in TOKENS}, "session": session, "last": until,
               **({"model": a["model"]} if "model" in a else {}),
               "messages": [moment(at) for at in a["messages"]],
               "calls": [decoded_call(text, a) for text in a["calls"].split()]} for a in entry["agents"]]
    if not agents:
        raise ValueError("no agents")
    return agents


def saved_stats(run_data, run, sessions):
    """({session: its agents}, the sessions whose entry can't be read) from the run's state, of either kind."""
    found, unreadable = {}, set()
    for kind in ("state", "implement"):
        try:
            stats = read_state(os.path.join(run_data, "runs", f"{run}-{kind}.json")).get("stats") or {}
            entries = {s: stats[s] for s in sessions if s in stats}
        except (OSError, ValueError, AttributeError, TypeError):
            continue
        for session, entry in entries.items():
            try:
                found[session] = decoded(session, entry)
            except (ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError):
                unreadable.add(session)
    return found, unreadable


def session_of(argument):
    return rollout.session_of(argument) if os.path.isfile(argument) else argument


def transcript_of(session):
    """The session's transcript, or None when there isn't exactly one that can be read."""
    try:
        [path] = lookups.resolve_transcripts([session])
    except SystemExit:
        return None
    return path if os.access(path, os.R_OK) else None


def without_transcript(run_data, run, arguments):
    """The arguments whose session has saved stats and no transcript to look anything up in."""
    saved, _ = saved_stats(run_data, run, [session_of(a) for a in arguments])
    return [a for a in arguments if session_of(a) in saved and not transcript_of(a)]


def shortfall(agents, path):
    """What a saved session's stats leave out, or None when they reach the end of its transcript."""
    name, until = agents[0]["name"], agents[0]["last"]
    to = f"{name}: saved up to {until:%Y-%m-%d %H:%M} UTC"
    try:
        last = max(filter(None, map(lookups.at_of, rollout.records(path))))
    except (OSError, ValueError, TypeError, AttributeError):
        return f"{to}, with no transcript to say whether it went on"
    short = (last - until).total_seconds()
    return f"{to}, {short / 60:.1f} minutes short of the session's end" if short >= 0.001 else None


def read_only(read_agents, wanted, others):
    """The agents of the wanted transcripts. The others are read too, as a message a fork repeats counts in the
    session that began first; one that can't be read is done without."""
    try:
        agents = read_agents([*others, *wanted])
    except Exception:
        if not others:
            raise
        agents = read_agents(wanted)
    sessions = {rollout.session_of(path) for path in wanted}
    return [a for a in agents if a["session"] in sessions]


def agents_of(run_data, run, arguments, read_agents):
    """The agents of the run's sessions, in the order given: from the saved stats, or read_agents(transcripts) for a
    session without them. A session's first agent has a "note" when its figures may not be the whole session's."""
    given = {}
    for argument in arguments:
        given.setdefault(session_of(argument), []).append(argument)
    saved, unreadable = saved_stats(run_data, run, given)
    unsaved = [a for s, named in given.items() if s not in saved for a in named]
    paths = dict(zip(unsaved, lookups.resolve_transcripts(unsaved)))
    kept = {s: transcript_of(given[s][0]) for s in saved}
    read = read_only(read_agents, [*paths.values()], [path for path in kept.values() if path]) if paths else []
    out = []
    for session in given:
        if session in saved:
            agents = [a for a in saved[session] if a["main"] or a["id"] not in given]
            note = shortfall(agents, kept[session])
        else:
            names = {rollout.session_of(paths[a]) for a in given[session]}
            agents = [a for a in read if a["session"] in names]
            unread = "what was saved can't be read, so this is from its transcript"
            note = f"{agents[0]['name']}: {unread}" if session in unreadable else None
        agents[0]["note"] = note
        out += agents
    return out


def notes(rows):
    """The lines that say which figures may not be the whole session's; empty when all are."""
    found = [row["note"] for row in rows if row.get("note")]
    return ["", "Stats saved at a stage end:", *(f"- {note}" for note in found)] if found else []


def main(argv):
    import timing

    if not argv:
        sys.exit("Usage: stage_stats.py <session id> [<another session of the run> ...]")
    [path] = lookups.resolve_transcripts(argv[:1])
    others = [found for found in map(transcript_of, argv[1:]) if found]
    agents = read_only(partial(timing.read_agents, now=datetime.now(timezone.utc)), [path], others)
    if not agents[0]["last"] or not (agents[0]["calls"] or agents[0]["tokens"]["calls"]):
        sys.exit(f"{path} holds nothing the stats readers know")
    print(json.dumps(encoded(agents)))


if __name__ == "__main__":
    main(sys.argv[1:])
