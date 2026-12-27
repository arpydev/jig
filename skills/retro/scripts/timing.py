#!/usr/bin/env python3
"""Show where a run's time went: each tool call timed from its transcripts, by agent, script, phase and lane.

Usage: python3 -I timing.py <runData> <run> <session id or .jsonl> [...]   # one run, oldest first

A session whose stats a stage end saved is read from those (stage_stats.py), any other from its transcript. Each
call is timed from its tool_use to its tool_result. A background Bash or Agent call runs to its last task
notification in any of the run's sessions, is marked background and isn't added to the time of the agent that waited
on it. Every interval falls in one lane: model (from a result or message to the next call or reply), script (a Bash
call that runs a workflow script, labelled by its first), tool (any other call) or developer (from Claude's last
message to the developer's reply, main sessions only). Intervals over 30 minutes are idle gaps, left out. Subagents
are the transcripts in <session-id>/subagents/, linked to the Agent call that started them by the toolUseId in their
.meta.json; that Agent call is left out of the lane totals and the slowest labels, since its time is the subagent's
own calls. A Codex rollout reads the same through rollout.py (an `exec` is a Bash call); its subagents are the
rollouts naming its thread as parent, with no swimlane parent.

It writes <runData>/runs/<run>-timing.html (one page: a swimlane per agent, bars by phase and by script, and the trend
across runs), puts the run's line in <runData>/timing.jsonl (a rerun replaces it), and prints the five slowest labels
and any script flagged by flags(). Phases end at each `drive.py done <step>` call; a run without them is split at each
developer message. Tokens count once per message id across every file, so a fork's repeated history counts once.

Labels are only a tool name or a script and subcommand: never command text, paths or results.
"""

import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import lookups  # noqa: E402
import rollout  # noqa: E402
import stage_stats  # noqa: E402

LANES = ("model", "script", "tool", "developer")
KINDS = ("cache_read", "cache_write", "output")


def label_of(name, tool_input, scripts):
    """(lane, label) for a tool call."""
    if name == "Bash":
        ran = lookups.scripts_in((tool_input or {}).get("command", ""), scripts)
        if ran:
            script, sub = ran[0]
            return "script", f"{script} {sub}" if sub else script
    return "tool", lookups.short_name(name)


def interval(lane, label, start, end, background=False, call_id=None):
    if start is None or end is None:
        return None
    seconds = (end - start).total_seconds()
    if seconds < 0 or seconds > lookups.IDLE_SECONDS:
        return None
    return {"lane": lane, "label": label, "start": start, "end": end, "seconds": seconds,
            "background": background, "id": call_id}


STEP = re.compile(r"^[a-z][a-z0-9-]{0,23}$")


def step_of(command):
    """The steps the command's `drive.py done <spec> <step>` segments mark done, joined with ", ", or None when no
    segment marks a plain step name done."""
    steps = []
    for words in lookups.segments(command):
        if lookups.program_of(words) != "drive.py":
            continue
        plain = [w for w in words[[os.path.basename(w) for w in words].index("drive.py") + 1:] if not w.startswith("-")]
        if plain[:1] == ["done"] and len(plain) > 2 and STEP.match(plain[2]):
            steps.append(plain[2])
    return ", ".join(steps) or None


NOT_FROM_DEVELOPER = ("<local-command-stdout>", "<local-command-stderr>", "<command-message>", "<command-name>",
                      "[Request interrupted by user", "This session is being continued from a previous conversation")


def whole_messages(events, tool_messages):
    """The events with each assistant message as a whole: a message that calls a tool is only its calls, and a
    reply is one event at its last line."""
    out = []
    for kind, value, at in events:
        if kind == "reply" and value in tool_messages:
            continue
        if kind == "reply" and value and out and out[-1][:2] == ("reply", value):
            out.pop()
        out.append((kind, value, at))
    return out


def agent_calls(scanned, scripts, main, notified, now=None):
    """One scanned transcript's timed intervals in order, the step each `drive.py done` call marks, and the times of its
    developer messages. notified: the run's last task notification by id. A `done` call with no result yet ends now."""
    events, calls, _, spend = scanned
    out, prev, last_assistant, steps, messages = [], None, None, {}, []
    for kind, value, at in whole_messages(events, spend["tool messages"]):
        notice = kind == "notice" or (kind == "developer" and lookups.is_task_notification(value))
        if kind == "developer" and value.startswith(NOT_FROM_DEVELOPER):
            continue
        if kind in ("call", "reply") and prev and prev[0] in ("developer", "result", "notice"):
            out.append(interval("model", "model", prev[1], at))
        if kind == "developer" and not notice and main:
            messages.append(at)
            if last_assistant:
                out.append(interval("developer", "developer", last_assistant, at))
        if kind == "call":
            name, tool_input = calls[value]
            lane, label = label_of(name, tool_input, scripts)
            step = step_of((tool_input or {}).get("command", "")) if name == "Bash" else None
            end = spend["ends"].get(value) or (now if step else None)
            background = bool((tool_input or {}).get("run_in_background"))
            if background:
                ends = [notified.get(key) for key in (value, spend["task ids"].get(value))]
                end = max((at for at in ends if at), default=end)
            out.append(interval(lane, label, at, end, background, value))
            if step:
                steps[value] = step
        if kind in ("call", "reply"):
            last_assistant = at
        elif kind == "developer" and not notice:
            last_assistant = None
        prev = ("notice" if notice else kind, at)
    return [c for c in out if c], steps, messages


def busy_seconds(intervals):
    """Seconds covered by the union of the intervals, so parallel calls count once."""
    total, end = 0.0, None
    for c in sorted(intervals, key=lambda c: c["start"]):
        if end is None or c["start"] >= end:
            total += c["seconds"]
            end = c["end"]
        elif c["end"] > end:
            total += (c["end"] - end).total_seconds()
            end = c["end"]
    return total


def clipped_seconds(intervals, start, end):
    """Seconds of the union of the intervals that fall between start and end (either may be None)."""
    parts = []
    for c in intervals:
        a = max(c["start"], start) if start else c["start"]
        b = min(c["end"], end) if end else c["end"]
        if b > a:
            parts.append({"start": a, "end": b, "seconds": (b - a).total_seconds()})
    return busy_seconds(parts)


def phases(agents, every):
    """[(name, seconds)]: phases end at each `drive.py done <step>` call an orchestrating session makes, or, in a run
    without them, at each developer message. Every interval of every agent counts once, background ones included."""
    marks = []
    for a in agents:
        if not a["main"]:
            continue
        for c in a["calls"]:
            if c["id"] in a["steps"]:
                marks.append((c["end"], a["steps"][c["id"]]))
    if marks:
        marks.sort()
        windows = [(name, marks[i - 1][0] if i else None, end) for i, (end, name) in enumerate(marks)]
        windows.append((f"after {marks[-1][1]}", marks[-1][0], None))
    else:
        cuts = sorted(at for a in agents for at in a["messages"] if at)
        bounds = [None] + cuts + [None]
        windows = [(None, bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1)]
    out = []
    for name, start, end in windows:
        seconds = clipped_seconds(every, start, end)
        if seconds:
            out.append((name or f"part {len(out) + 1}", seconds))
    return out


def read_meta(path):
    try:
        with open(path[: -len(".jsonl")] + ".meta.json", encoding="utf-8") as f:
            return json.load(f).get("toolUseId")
    except (OSError, ValueError, AttributeError):
        return None


def is_count(value):
    return isinstance(value, int) and not isinstance(value, bool)


def count_of(usage, key):
    return usage[key] if is_count(usage.get(key)) else 0


def read_usage(path):
    """{message id: usage} for the assistant messages in a transcript, in order. One message can span several
    lines that repeat its usage, so the last line wins; a line with no id is its own message, in this file only."""
    out = {}
    for number, entry in enumerate(rollout.records(path)):
        message = entry.get("message") if isinstance(entry, dict) else None
        usage = message.get("usage") if isinstance(message, dict) else None
        if entry.get("type") != "assistant" or not isinstance(usage, dict):
            continue
        read, write = count_of(usage, "cache_read_input_tokens"), count_of(usage, "cache_creation_input_tokens")
        uncached = count_of(usage, "input_tokens")
        out[message.get("id") or ("line", path, number)] = {
            "cache_read": read, "cache_write": write + uncached, "output": count_of(usage, "output_tokens"),
            "context": read + write + uncached, "model": message.get("model") or "unknown"}
    return out


def by_model(usages):
    """{model: its tokens by kind}, leaving out a model that used none."""
    out = {}
    for usage in usages:
        if any(usage[kind] for kind in KINDS):
            totals = out.setdefault(usage["model"], dict.fromkeys(KINDS, 0))
            for kind in KINDS:
                totals[kind] += usage[kind]
    return out


def started(path):
    """When the transcript's own session began: its first entry carrying its own session id, as a fork's copied
    history keeps its parent's id and times, or else its first entry."""
    own_id, first = rollout.session_of(path), ""
    for entry in rollout.records(path):
        if not isinstance(entry, dict) or not isinstance(entry.get("timestamp"), str):
            continue
        if entry.get("sessionId") == own_id:
            return entry["timestamp"]
        first = first or entry["timestamp"]
    return first


def tokens_of(transcripts):
    """A row per transcript path, in the order given: tokens by kind (uncached input counts with cache writes, both
    being fresh), the model calls it made itself, its context at the first and the peak, and, for a session that
    began as a fork, the context it carried over. A message in several transcripts counts once, in the one whose
    session started first (by path on a tie); a transcript's leading messages already counted are what a fork carries over."""
    seen, rows = set(), {}
    for transcript in sorted(set(transcripts), key=lambda path: (started(path), path)):
        messages = read_usage(transcript)
        carried, own, leading = None, [], True
        for key, usage in messages.items():
            if key in seen:
                if leading:
                    carried = usage["context"]
                continue
            leading = False
            own.append(usage)
        seen.update(messages)
        row = {kind: sum(u[kind] for u in own) for kind in KINDS}
        row.update({"calls": len(own), "first": own[0]["context"] if own else 0,
                    "peak": max((u["context"] for u in own), default=0), "carried": carried, "model": by_model(own)})
        rows[transcript] = row
    return [rows[transcript] for transcript in transcripts]


def read_agents(paths, scripts=None, now=None):
    """What each session and subagent did, read from the sessions' transcripts."""
    scripts = lookups.workflow_scripts(lookups.skill_roots()) if scripts is None else scripts
    paths = list(dict.fromkeys(paths))
    transcripts = [(t, path) for path in paths for t in [path, *rollout.subagents_not_given(path, paths)]]
    scanned = {t: lookups.scan([t]) for t, _ in transcripts}
    notified = {}
    for _, _, _, spend in scanned.values():
        for key, at in spend["notified"].items():
            notified[key] = max(at, notified.get(key, at))
    agents = []
    for transcript, path in transcripts:
        main, last = transcript == path, scanned[transcript][3]["last"]
        calls, steps, messages = agent_calls(scanned[transcript], scripts, main, notified, now)
        agents.append({"name": rollout.label_of(transcript, main), "parent": None if main else read_meta(transcript),
                       "calls": calls, "steps": steps, "messages": messages, "main": main, "last": last,
                       "id": rollout.session_of(transcript), "session": rollout.session_of(path)})
    for a, row in zip(agents, tokens_of([t for t, _ in transcripts])):
        a["model"], a["tokens"] = row.pop("model"), row
    return agents


def analyse(paths, scripts=None):
    return totals(read_agents(paths, scripts))


def totals(agents):
    owner = {c["id"]: a["name"] for a in agents for c in a["calls"] if c["id"]}
    for a in agents:
        if a["parent"]:
            a["parent"] = (owner[a["parent"]], a["parent"]) if a["parent"] in owner else None
        a["seconds"] = busy_seconds([c for c in a["calls"] if not c["background"]])
    every = [c for a in agents for c in a["calls"]]
    started_subagent = {a["parent"][1] for a in agents if a["parent"]}
    own = [c for c in every if c["id"] not in started_subagent]
    lanes = {lane: busy_seconds([c for c in own if c["lane"] == lane and not c["background"]]) for lane in LANES}
    return {"agents": agents, "lanes": lanes, "phases": phases(agents, every), "total": busy_seconds(every),
            "scripts": per_label(c for c in every if c["lane"] == "script"),
            "labels": per_label(c for c in own if c["lane"] in ("script", "tool"))}


def per_label(intervals):
    """{label: {"calls", "seconds"}} over the intervals."""
    out = {}
    for c in intervals:
        row = out.setdefault(c["label"], {"calls": 0, "seconds": 0.0})
        row["calls"] += 1
        row["seconds"] += c["seconds"]
    return out


COLOURS = {"model": 1, "script": 2, "tool": 3, "developer": 4}
SERIES = [("#2a78d6", "#3987e5"), ("#eb6834", "#d95926"), ("#1baf7a", "#199e70"), ("#eda100", "#c98500")]
FLAG_RATIO = 1.5
HISTORY = 5


def minutes(seconds):
    return round(seconds / 60, 1)


def skill_of(run_data, run):
    try:
        with open(os.path.join(run_data, "runs", f"{run}.md"), encoding="utf-8") as f:
            for line in f:
                if line.startswith("Skill:"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return ""


KIND_NAMES = {"cache_read": "cache read", "cache_write": "cache write", "output": "output"}


def total_of(row):
    return sum(row[kind] for kind in KINDS)


def token_totals(found):
    """The run's tokens per kind and, over all kinds, for its orchestrating sessions and for its subagents."""
    agents = found["agents"]
    out = {kind: sum(a["tokens"][kind] for a in agents) for kind in KINDS}
    out["orchestrators"] = sum(total_of(a["tokens"]) for a in agents if a["main"])
    out["subagents"] = sum(total_of(a["tokens"]) for a in agents if not a["main"])
    return out


def line_for(run, found, skill):
    ends = [c["end"] for a in found["agents"] for c in a["calls"]]
    phase_minutes = {}
    for name, seconds in found["phases"]:
        phase_minutes[name] = minutes(phase_minutes.get(name, 0) * 60 + seconds)
    return {"run": run, "date": max(ends).date().isoformat() if ends else "", "skill": skill,
            "minutes": minutes(found["total"]),
            "lanes": {lane: minutes(s) for lane, s in found["lanes"].items()},
            "phases": phase_minutes,
            "scripts": {k: {"calls": v["calls"], "seconds": round(v["seconds"], 1)}
                        for k, v in sorted(found["scripts"].items())},
            "tokens": token_totals(found)}


def parsed(text):
    try:
        return json.loads(text)
    except ValueError:
        return None


def record(path, line):
    """Write the run's line into timing.jsonl, replacing its old line in place and keeping any line it can't
    read as it was. Returns every run's line."""
    texts = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            texts = [text.rstrip("\n") for text in f if text.strip()]
    new = json.dumps(line, ensure_ascii=False)
    runs = [parsed(text) for text in texts]
    at = next((i for i, old in enumerate(runs) if isinstance(old, dict) and old.get("run") == line["run"]), None)
    if at is None:
        texts.append(new)
    else:
        texts[at] = new
    temporary = path + ".tmp"
    try:
        with open(temporary, "w", encoding="utf-8") as f:
            f.writelines(text + "\n" for text in texts)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    return [old for old in map(parsed, texts) if isinstance(old, dict)]


def median(values):
    values = sorted(values)
    middle = len(values) // 2
    return values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2


def seconds_per_call(old, name):
    """A recorded run's seconds per call of a script and subcommand, or None when its line doesn't hold them."""
    scripts = old.get("scripts") if isinstance(old, dict) else None
    row = scripts.get(name) if isinstance(scripts, dict) else None
    if not isinstance(row, dict):
        return None
    seconds, calls = row.get("seconds"), row.get("calls")
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (seconds, calls)) or calls <= 0:
        return None
    return seconds / calls


def flags(line, lines):
    """[(script, seconds per call, median)] for each script and subcommand whose seconds per call is at least
    FLAG_RATIO times its median over the last HISTORY other runs that used it."""
    out = []
    for name in line["scripts"]:
        past = [seconds_per_call(old, name) for old in lines if not isinstance(old, dict) or old.get("run") != line["run"]]
        past = [p for p in past if p is not None][-HISTORY:]
        per_call = seconds_per_call(line, name)
        if past and per_call is not None and per_call >= FLAG_RATIO * median(past):
            out.append((name, per_call, median(past)))
    return out


def token_flags(line, lines):
    """[(name, tokens, median)] for each token total of the run (a kind, orchestrators or subagents) that is at
    least FLAG_RATIO times its median, when above 0, over the last HISTORY other runs that recorded it."""
    def number(entry, name):
        tokens = entry.get("tokens") if isinstance(entry, dict) else None
        value = tokens.get(name) if isinstance(tokens, dict) else None
        return value if is_count(value) else None

    out = []
    for name in (*KINDS, "orchestrators", "subagents"):
        past = [number(old, name) for old in lines if not isinstance(old, dict) or old.get("run") != line["run"]]
        past = [p for p in past if p is not None][-HISTORY:]
        value = number(line, name)
        if past and value is not None and median(past) > 0 and value >= FLAG_RATIO * median(past):
            out.append((name, value, median(past)))
    return out


def biggest_spenders(found, count=5):
    """[(agent, tokens)] for the agents that used the most tokens, over all kinds."""
    return sorted([(a["name"], total_of(a["tokens"])) for a in found["agents"]], key=lambda row: (-row[1], row[0]))[:count]


def slowest(found, count=5):
    """The script and tool labels with the most seconds. An Agent call that started a subagent is left out, as
    its time is the subagent's own calls."""
    return sorted(found["labels"].items(), key=lambda kv: (-kv[1]["seconds"], kv[0]))[:count]


def summary(run, found, line, lines, page):
    lanes = ", ".join(f"{lane} {line['lanes'][lane]}" for lane in LANES)
    out = [f"Run {run}: {line['minutes']} minutes ({lanes}). Page: {page}", "", "Slowest:"]
    for i, (label, row) in enumerate(slowest(found), 1):
        out.append(f"  {i}. {label}: {row['seconds']:.0f} s, {row['calls']} time{'s' if row['calls'] != 1 else ''}")
    out += ["", f"Slower than usual ({FLAG_RATIO - 1:.0%} or more above the median of the last {HISTORY} runs that "
                "used it):"]
    out += [f"  {name}: {per_call:.1f} s per call against {usual:.1f} s" for name, per_call, usual in flags(line, lines)] or ["  none"]
    all_tokens = sum(total_of(a["tokens"]) for a in found["agents"]) or 1
    out += ["", "Biggest token spenders:"]
    out += [f"  {i}. {name}: {tokens:,} tokens ({tokens / all_tokens:.0%})"
            for i, (name, tokens) in enumerate(biggest_spenders(found), 1)] or ["  none"]
    sessions = []
    for a in found["agents"]:
        if a["main"]:
            row = a["tokens"]
            fork = f", began as a fork carrying {row['carried']:,} tokens of context" if row["carried"] is not None else ""
            sessions.append(f"  {a['name']}: first call {row['first']:,}, peak {row['peak']:,}, "
                            f"{row['calls']} call{'s' if row['calls'] != 1 else ''}{fork}")
    out += ["", "Orchestrating sessions:"] + (sessions or ["  none"])
    out += ["", f"More tokens than usual ({FLAG_RATIO - 1:.0%} or more above the median of the last {HISTORY} runs):"]
    out += [f"  {name}: {value:,} against {usual:,.0f}" for name, value, usual in token_flags(line, lines)] or ["  none"]
    return "\n".join(out + stage_stats.notes(found["agents"]))


CSS = """
.viz-root { color-scheme: light; --surface-1: #fcfcfb; --text-primary: #0b0b0b; --text-secondary: #52514e;
  --grid: #e4e3df; --border: #d6d5cf; """ + " ".join(
    f"--series-{i + 1}: {light};" for i, (light, _) in enumerate(SERIES)) + """ }
@media (prefers-color-scheme: dark) { .viz-root { color-scheme: dark; --surface-1: #1a1a19; --text-primary: #f0efec;
  --text-secondary: #c3c2b7; --grid: #383835; --border: #4a4945; """ + " ".join(
    f"--series-{i + 1}: {dark};" for i, (_, dark) in enumerate(SERIES)) + """ } }
body { margin: 0; }
.viz-root { background: var(--surface-1); color: var(--text-primary); font: 15px/1.5 system-ui, sans-serif;
  padding: 24px; max-width: 960px; margin: 0 auto; min-height: 100vh; }
h1 { font-size: 24px; margin: 0 0 4px; } h2 { font-size: 18px; margin: 32px 0 4px; }
p { color: var(--text-secondary); margin: 4px 0 12px; }
.tiles { display: flex; gap: 16px; flex-wrap: wrap; margin: 12px 0; }
.tile { border: 1px solid var(--border); border-radius: 8px; padding: 12px 16px; min-width: 120px; }
.tile .value { font-size: 28px; font-weight: 600; display: block; }
.tile .label { font-size: 13px; color: var(--text-secondary); }
.legend { display: flex; gap: 16px; flex-wrap: wrap; font-size: 13px; color: var(--text-secondary); margin: 4px 0; }
.swatch { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 6px; }
.line-key { display: inline-block; width: 14px; height: 2px; margin-right: 6px; vertical-align: middle; }
svg { display: block; }
svg text { fill: var(--text-secondary); font-size: 11px; }
svg .grid { stroke: var(--grid); stroke-width: 1; }
svg .mark:hover { opacity: 0.75; }
table { border-collapse: collapse; width: 100%; font-size: 13px; margin: 8px 0; }
th, td { text-align: left; padding: 4px 8px; border-bottom: 1px solid var(--grid); }
th { color: var(--text-secondary); font-weight: 600; }
details summary { cursor: pointer; color: var(--text-secondary); font-size: 13px; }
"""
WIDTH = 900
BREAK_PX = 12


def esc(text):
    return html.escape(str(text), quote=True)


def colour(lane):
    return f"var(--series-{COLOURS[lane]})"


def legend():
    keys = "".join(f'<span><span class="swatch" style="background: {colour(lane)}"></span>{lane}</span>'
                   for lane in LANES)
    keys += ('<span><span class="swatch" style="border: 1px dashed var(--text-secondary)"></span>'
             'background (outline only)</span>')
    return f'<div class="legend">{keys}</div>'


def table(head, rows):
    cells = "".join(f"<th>{esc(h)}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{esc(v)}</td>" for v in row) + "</tr>" for row in rows)
    return f"<details><summary>Table view</summary><table><tr>{cells}</tr>{body}</table></details>"


def swimlanes(found):
    """One row per agent, a bar per interval from its start to its end, coloured by lane. A background call
    is an outline, since its time isn't the agent's own. The axis closes up each idle gap to a dashed line."""
    every = [c for a in found["agents"] for c in a["calls"]]
    if not every:
        return "<p>No timed calls.</p>"
    stretches = busy_stretches(every)
    offsets = [0.0]
    for start, end in stretches:
        offsets.append(offsets[-1] + (end - start).total_seconds())
    span = max(1.0, offsets[-1])
    left, row, top = 150, 28, 22
    height = top + row * len(found["agents"]) + 8
    usable = WIDTH - left - 8 - BREAK_PX * (len(stretches) - 1)
    def px(i, seconds):
        return left + BREAK_PX * i + usable * seconds / span

    def x(at):
        i = max(i for i, (start, _) in enumerate(stretches) if start <= at)
        return px(i, offsets[i] + (at - stretches[i][0]).total_seconds())

    step = next(s for s in (60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 10 ** 9) if span / s <= 10)
    out = [f'<svg viewBox="0 0 {WIDTH} {height}" width="100%" role="img" aria-label="Calls per agent over time">']
    for tick in range(0, int(span) + 1, step):
        at = px(max(i for i, o in enumerate(offsets[:-1]) if o <= tick), tick)
        out.append(f'<line class="grid" x1="{at:.1f}" x2="{at:.1f}" y1="{top - 6}" y2="{height}"/>'
                   f'<text x="{at:.1f}" y="{top - 10}" text-anchor="middle">{tick // 60} min</text>')
    for i in range(1, len(stretches)):
        at = px(i - 1, offsets[i]) + BREAK_PX / 2
        idle = (stretches[i][0] - stretches[i - 1][1]).total_seconds()
        out.append(f'<line class="grid" x1="{at:.1f}" x2="{at:.1f}" y1="{top - 6}" y2="{height}" stroke-dasharray="2 3">'
                   f'<title>idle {idle / 60:.0f} min</title></line>')
    for i, agent in enumerate(found["agents"]):
        y = top + row * i
        out.append(f'<g class="lane"><text x="{left - 8}" y="{y + row / 2 + 4:.1f}" text-anchor="end">{esc(agent["name"])}</text>')
        for c in sorted(agent["calls"], key=lambda c: c["start"]):
            x0, width = x(c["start"]), max(1.5, x(c["end"]) - x(c["start"]))
            style = (f'fill="none" stroke="{colour(c["lane"])}" stroke-width="1.5" stroke-dasharray="3 2"'
                     if c["background"] else f'fill="{colour(c["lane"])}"')
            tip = f'{c["label"]} · {c["seconds"]:.0f} s' + (" · background" if c["background"] else "")
            out.append(f'<rect class="mark" x="{x0:.1f}" y="{y + 6}" width="{width:.1f}" height="{row - 12}" rx="2" '
                       f'{style}><title>{esc(tip)}</title></rect>')
        out.append("</g>")
    rows = [(a["name"], f"{a['parent'][0]} ({a['parent'][1][:12]})" if a["parent"] else "",
             minutes(a["seconds"]), len([c for c in a["calls"] if c["lane"] in ("script", "tool")])) for a in found["agents"]]
    return (legend() + "\n".join(out) + "</svg>"
            + table(("Agent", "Started by", "Own minutes", "Calls"), rows))


def busy_stretches(intervals):
    """[(start, end)] of the run's busy stretches: intervals closer together than an idle gap join up."""
    out = []
    for c in sorted(intervals, key=lambda c: c["start"]):
        if out and (c["start"] - out[-1][1]).total_seconds() <= lookups.IDLE_SECONDS:
            out[-1] = (out[-1][0], max(out[-1][1], c["end"]))
        else:
            out.append((c["start"], c["end"]))
    return out


def bars(items, unit, note):
    """Horizontal bars, one per (label, value, detail), with the value written at the end of each bar."""
    if not items:
        return f"<p>{esc(note)}</p>"
    left, row = 220, 26
    peak = max(v for _, v, _ in items) or 1
    out = [f'<svg viewBox="0 0 {WIDTH} {row * len(items) + 4}" width="100%" role="img" aria-label="{esc(note)}">']
    for i, (label, value, detail) in enumerate(items):
        y = row * i + 4
        width = max(2.0, (WIDTH - left - 90) * value / peak)
        out.append(f'<text x="{left - 8}" y="{y + 13}" text-anchor="end">{esc(label)}</text>'
                   f'<rect class="mark" x="{left}" y="{y}" width="{width:.1f}" height="{row - 8}" rx="4" '
                   f'fill="var(--series-1)"><title>{esc(label)}: {value} {unit}{esc(detail)}</title></rect>'
                   f'<text x="{left + width + 6:.1f}" y="{y + 13}">{value} {unit}{esc(detail)}</text>')
    return "\n".join(out) + "</svg>" + table(("Label", unit), [(label, f"{value}{detail}") for label, value, detail in items])


def token_chart(found):
    """One stacked bar per agent, a segment per kind, and the tokens written at the end of each bar."""
    agents = found["agents"]
    if not any(total_of(a["tokens"]) for a in agents):
        return "<p>No token usage recorded.</p>"
    left, row = 150, 28
    peak = max(total_of(a["tokens"]) for a in agents)
    usable = WIDTH - left - 110
    keys = "".join(f'<span><span class="swatch" style="background: var(--series-{i + 1})"></span>{KIND_NAMES[kind]}</span>'
                   for i, kind in enumerate(KINDS))
    out = [f'<svg viewBox="0 0 {WIDTH} {row * len(agents) + 4}" width="100%" role="img" aria-label="Tokens per agent">']
    for i, a in enumerate(agents):
        y = row * i + 4
        out.append(f'<g class="token-bar"><text x="{left - 8}" y="{y + 15}" text-anchor="end">{esc(a["name"])}</text>')
        x, tokens = left, a["tokens"]
        for j, kind in enumerate(KINDS):
            if not tokens[kind]:
                continue
            width = max(1.0, usable * tokens[kind] / peak)
            out.append(f'<rect class="mark" x="{x:.1f}" y="{y}" width="{width:.1f}" height="{row - 8}" '
                       f'fill="var(--series-{j + 1})"><title>{esc(a["name"])} · {KIND_NAMES[kind]}: '
                       f'{tokens[kind]:,}</title></rect>')
            x += width
        out.append(f'<text x="{x + 6:.1f}" y="{y + 15}">{total_of(tokens):,}</text></g>')
    rows = [(a["name"], "orchestrator" if a["main"] else "subagent", *(f"{a['tokens'][kind]:,}" for kind in KINDS))
            for a in agents]
    return (f'<div class="legend">{keys}</div>' + "\n".join(out) + "</svg>"
            + table(("Agent", "Kind", *(KIND_NAMES[kind] for kind in KINDS)), rows))


def trend(lines):
    """Total minutes and minutes per lane across the runs in timing.jsonl, oldest first."""
    if not lines:
        return "<p>No runs recorded yet.</p>"
    series = [("total", "var(--text-primary)", [line.get("minutes", 0) for line in lines])]
    series += [(lane, colour(lane), [(line.get("lanes") or {}).get(lane, 0) for line in lines]) for lane in LANES]
    left, top, bottom, h = 48, 12, 28, 220
    peak = max(max(values) for _, _, values in series) or 1
    def x(i):
        return left + 20 + (WIDTH - left - 40) * (i / max(1, len(lines) - 1))
    def y(v):
        return top + (h - top - bottom) * (1 - v / peak)
    out = [f'<svg viewBox="0 0 {WIDTH} {h}" width="100%" role="img" aria-label="Minutes per run">']
    for frac in (0, 0.5, 1):
        out.append(f'<line class="grid" x1="{left}" x2="{WIDTH}" y1="{y(peak * frac):.1f}" y2="{y(peak * frac):.1f}"/>'
                   f'<text x="{left - 6}" y="{y(peak * frac) + 4:.1f}" text-anchor="end">{peak * frac:.0f} min</text>')
    every = max(1, len(lines) // 10)
    for i, line in enumerate(lines):
        if i % every == 0:
            out.append(f'<text x="{x(i):.1f}" y="{h - 8}" text-anchor="middle">{esc(line.get("run", ""))}</text>')
    for name, stroke, values in series:
        if len(values) > 1:
            points = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(values))
            out.append(f'<polyline points="{points}" fill="none" stroke="{stroke}" stroke-width="2"/>')
        for i, v in enumerate(values):
            out.append(f'<circle class="mark" cx="{x(i):.1f}" cy="{y(v):.1f}" r="4" fill="{stroke}" '
                       f'stroke="var(--surface-1)" stroke-width="2"><title>{esc(lines[i].get("run", ""))} · '
                       f'{name}: {v} min</title></circle>')
    keys = "".join(f'<span><span class="line-key" style="background: {stroke}"></span>{name}</span>'
                   for name, stroke, _ in series)
    rows = [(line.get("run", ""), line.get("date", ""), line.get("minutes", 0),
             *((line.get("lanes") or {}).get(lane, 0) for lane in LANES)) for line in lines]
    return (f'<div class="legend">{keys}</div>' + "\n".join(out) + "</svg>"
            + table(("Run", "Date", "Total minutes", *LANES), rows))


def render(run, found, line, lines):
    tiles = [("minutes in all", line["minutes"])] + [(f"{lane} minutes", line["lanes"][lane]) for lane in LANES]
    phase_bars = [(name, minutes(seconds), "") for name, seconds in found["phases"]]
    script_bars = [(name, round(v["seconds"]), f" · {v['calls']} call{'s' if v['calls'] != 1 else ''}")
                   for name, v in sorted(found["scripts"].items(), key=lambda kv: -kv[1]["seconds"])]
    parts = [
        f"<h1>Where run {esc(run)}'s time went</h1>",
        "<p>From the run's saved stats and transcripts. Idle gaps over 30 minutes are left out. Lane minutes leave out "
        "background calls, which are drawn as outlines.</p>",
        '<div class="tiles">' + "".join(f'<div class="tile"><span class="value">{v}</span>'
                                         f'<span class="label">{esc(k)}</span></div>' for k, v in tiles) + "</div>",
        "<h2>Agents</h2>", swimlanes(found),
        "<h2>Tokens</h2>", "<p>Per agent, over the whole run: a message repeated in a forked session counts once.</p>",
        token_chart(found),
        "<h2>Phases</h2>", bars(phase_bars, "min", "No phases."),
        "<h2>Scripts and subcommands</h2>", bars(script_bars, "s", "No workflow scripts ran."),
        "<h2>Trend across runs</h2>", trend(lines),
    ]
    return ('<!doctype html><html lang="en-GB"><head><meta charset="utf-8">'
            f"<title>Run {esc(run)}: timing</title><style>{CSS}</style></head><body><main class=\"viz-root\">"
            + "\n".join(parts) + "</main></body></html>\n")


def main(argv):
    if len(argv) < 3:
        sys.exit("Usage: timing.py <runData> <run> <session id or .jsonl> [...]")
    run_data, run = os.path.expanduser(argv[0]), argv[1]
    found = totals(stage_stats.agents_of(run_data, run, argv[2:], read_agents))
    line = line_for(run, found, skill_of(run_data, run))
    lines = record(os.path.join(run_data, "timing.jsonl"), line)
    page = os.path.join(run_data, "runs", f"{run}-timing.html")
    os.makedirs(os.path.dirname(page), exist_ok=True)
    with open(page, "w", encoding="utf-8") as f:
        f.write(render(run, found, line, lines))
    print(summary(run, found, line, lines, page))


if __name__ == "__main__":
    main(sys.argv[1:])
