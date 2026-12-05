#!/usr/bin/env python3
"""Show where a run's time went: each tool call timed from its transcripts, by agent, script, phase and lane.

Usage:
  python3 -I timing.py <runData> <run> <session.jsonl> [<session.jsonl> ...]   # one run, oldest first

Each call is timed from its tool_use to its tool_result. A background Bash or Agent call runs to its
task notification, is marked background and isn't added to the time of the agent that waited on it.
Every interval falls in one lane: model (from a result or message to the next call or reply), script
(a Bash call that runs a workflow script), tool (any other call) or developer (from Claude's last message
to the developer's reply, main sessions only). Intervals over 30 minutes are idle gaps, left out.
Subagents are the transcripts in <session-id>/subagents/, linked to the Agent call that started them by
the toolUseId in their .meta.json.

It writes <runData>/runs/<run>-timing.html (one self-contained page: a swimlane per agent, bars by phase
and by script and subcommand, and the trend across runs), puts the run's line in <runData>/timing.jsonl
(a rerun replaces it), and prints the five slowest labels and any script and subcommand whose seconds per
call is 50% or more above its median over the last five runs that used it. Phases end at each
`drive.py done <step>` call; a run without them is split at each developer message.

Labels are only a tool name or a script and subcommand: never command text, paths or results.
"""

import html
import json
import os
import sys
from glob import glob

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import lookups  # noqa: E402

LANES = ("model", "script", "tool", "developer")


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


def step_of(command):
    """The step a `drive.py done <spec> <step>` command marks done: its last plain word."""
    words = [w for w in lookups.tokens(command.split("done", 1)[-1]) if not w.startswith("-")]
    return words[-1] if words and STEP.match(words[-1]) else "step"


def agent_calls(path, scripts, main):
    """One transcript's timed intervals in order, the step each `drive.py done` call marks, and the times
    of its developer messages."""
    events, calls, _, spend = lookups.scan([path])
    out, prev, last_assistant, steps, messages = [], None, None, {}, []
    for kind, value, at in events:
        notice = kind == "developer" and value.startswith("<task-notification>")
        if kind in ("call", "reply") and prev and prev[0] in ("developer", "result", "notice"):
            out.append(interval("model", "model", prev[1], at))
        if kind == "developer" and not notice and main:
            messages.append(at)
            if last_assistant:
                out.append(interval("developer", "developer", last_assistant, at))
        if kind == "call":
            name, tool_input = calls[value]
            lane, label = label_of(name, tool_input, scripts)
            end = spend["ends"].get(value)
            background = bool((tool_input or {}).get("run_in_background"))
            if background:
                task = spend["task ids"].get(value)
                end = spend["notified"].get(value) or spend["notified"].get(task) or end
            out.append(interval(lane, label, at, end, background, value))
            if label == "drive.py done":
                steps[value] = step_of(tool_input.get("command", ""))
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


STEP = lookups.SUBCOMMAND


def phases(agents, every):
    """[(name, seconds)]: phases end at each `drive.py done <step>` call, or, in a run without them, at each
    developer message. Every interval of every agent counts once, background ones included."""
    marks = []
    for a in agents:
        for c in a["calls"]:
            if c["label"] == "drive.py done":
                marks.append((c["end"], a["steps"].get(c["id"], "step")))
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


def analyse(paths, scripts=None):
    scripts = lookups.workflow_scripts(lookups.skill_roots()) if scripts is None else scripts
    agents = []
    for path in paths:
        transcripts = [(path, True)] + [(sub, False) for sub in sorted(
            glob(os.path.join(os.path.splitext(path)[0], "subagents", "*.jsonl")))]
        for transcript, main in transcripts:
            calls, steps, messages = agent_calls(transcript, scripts, main)
            name = os.path.basename(transcript)[:-len(".jsonl")]
            agents.append({"name": name[:8] if main else name[:14], "parent": None if main else read_meta(transcript),
                           "calls": calls, "steps": steps, "messages": messages})
    owner = {c["id"]: a["name"] for a in agents for c in a["calls"] if c["id"]}
    for a in agents:
        if a["parent"]:
            a["parent"] = (owner[a["parent"]], a["parent"]) if a["parent"] in owner else None
        a["seconds"] = busy_seconds([c for c in a["calls"] if not c["background"]])
    every = [c for a in agents for c in a["calls"]]
    lanes = {lane: sum(c["seconds"] for c in every if c["lane"] == lane and not c["background"]) for lane in LANES}
    found_scripts = {}
    for c in every:
        if c["lane"] == "script":
            row = found_scripts.setdefault(c["label"], {"calls": 0, "seconds": 0.0})
            row["calls"] += 1
            row["seconds"] += c["seconds"]
    return {"agents": agents, "lanes": lanes, "scripts": found_scripts, "phases": phases(agents, every),
            "total": busy_seconds(every)}


# why: each lane keeps a fixed series slot, whose colours were checked for contrast in light and dark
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
                        for k, v in sorted(found["scripts"].items())}}


def read_lines(path):
    out = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for text in f:
                try:
                    out.append(json.loads(text))
                except ValueError:
                    continue
    return out


def record(path, line):
    """Write the run's line into timing.jsonl, replacing its old line in place. Returns every line."""
    lines = read_lines(path)
    at = next((i for i, old in enumerate(lines) if old.get("run") == line["run"]), None)
    if at is None:
        lines.append(line)
    else:
        lines[at] = line
    with open(path, "w", encoding="utf-8") as f:
        f.writelines(json.dumps(old, ensure_ascii=False) + "\n" for old in lines)
    return lines


def median(values):
    values = sorted(values)
    middle = len(values) // 2
    return values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2


def flags(line, lines):
    """[(script, seconds per call, median)] for each script and subcommand whose seconds per call is 50% or
    more above its median over the last five other runs that used it."""
    out = []
    for name, now in line["scripts"].items():
        past = [old["scripts"][name] for old in lines
                if old.get("run") != line["run"] and (old.get("scripts") or {}).get(name, {}).get("calls")]
        past = [p["seconds"] / p["calls"] for p in past[-HISTORY:]]
        per_call = now["seconds"] / now["calls"]
        if past and per_call >= FLAG_RATIO * median(past):
            out.append((name, per_call, median(past)))
    return out


def slowest(found, count=5):
    totals = {}
    for a in found["agents"]:
        for c in a["calls"]:
            row = totals.setdefault(c["label"], [0, 0.0])
            row[0] += 1
            row[1] += c["seconds"]
    return sorted(totals.items(), key=lambda kv: (-kv[1][1], kv[0]))[:count]


def summary(run, found, line, lines, page):
    lanes = ", ".join(f"{lane} {line['lanes'][lane]}" for lane in LANES)
    out = [f"Run {run}: {line['minutes']} minutes ({lanes}). Page: {page}", "", "Slowest:"]
    for i, (label, (count, seconds)) in enumerate(slowest(found), 1):
        out.append(f"  {i}. {label}: {seconds:.0f} s, {count} time{'s' if count != 1 else ''}")
    flagged = flags(line, lines)
    out += ["", f"Slower than usual (50% or more above the median of the last {HISTORY} runs that used it):"]
    out += [f"  {name}: {per_call:.1f} s per call against {usual:.1f} s" for name, per_call, usual in flagged] or ["  none"]
    return "\n".join(out)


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


def esc(text):
    return html.escape(str(text), quote=True)


def colour(lane):
    return f"var(--series-{COLOURS[lane]})"


def legend(with_background=True):
    keys = "".join(f'<span><span class="swatch" style="background: {colour(lane)}"></span>{lane}</span>'
                   for lane in LANES)
    if with_background:
        keys += ('<span><span class="swatch" style="border: 1px dashed var(--text-secondary)"></span>'
                 'background (outline only)</span>')
    return f'<div class="legend">{keys}</div>'


def table(head, rows):
    cells = "".join(f"<th>{esc(h)}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{esc(v)}</td>" for v in row) + "</tr>" for row in rows)
    return f"<details><summary>Table view</summary><table><tr>{cells}</tr>{body}</table></details>"


def swimlanes(found):
    """One row per agent, a bar per interval from its start to its end, coloured by lane. A background call
    is an outline, since its time isn't the agent's own."""
    every = [c for a in found["agents"] for c in a["calls"]]
    if not every:
        return "<p>No timed calls.</p>"
    first, last = min(c["start"] for c in every), max(c["end"] for c in every)
    span = max(1.0, (last - first).total_seconds())
    left, row, top = 150, 28, 22
    height = top + row * len(found["agents"]) + 8
    x = lambda at: left + (WIDTH - left - 8) * (at - first).total_seconds() / span
    step = next(s for s in (60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 10 ** 9) if span / s <= 10)
    out = [f'<svg viewBox="0 0 {WIDTH} {height}" width="100%" role="img" aria-label="Calls per agent over time">']
    for tick in range(0, int(span) + 1, step):
        px = left + (WIDTH - left - 8) * tick / span
        out.append(f'<line class="grid" x1="{px:.1f}" x2="{px:.1f}" y1="{top - 6}" y2="{height}"/>'
                   f'<text x="{px:.1f}" y="{top - 10}" text-anchor="middle">{tick // 60} min</text>')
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


def trend(lines):
    """Total minutes and minutes per lane across the runs in timing.jsonl, oldest first."""
    if not lines:
        return "<p>No runs recorded yet.</p>"
    series = [("total", "var(--text-primary)", [line.get("minutes", 0) for line in lines])]
    series += [(lane, colour(lane), [(line.get("lanes") or {}).get(lane, 0) for line in lines]) for lane in LANES]
    left, top, bottom, h = 48, 12, 28, 220
    peak = max(max(values) for _, _, values in series) or 1
    x = lambda i: left + 20 + (WIDTH - left - 40) * (i / max(1, len(lines) - 1))
    y = lambda v: top + (h - top - bottom) * (1 - v / peak)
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
        "<p>From the run's transcripts. Idle gaps over 30 minutes are left out. Lane minutes leave out "
        "background calls, which are drawn as outlines.</p>",
        '<div class="tiles">' + "".join(f'<div class="tile"><span class="value">{v}</span>'
                                         f'<span class="label">{esc(k)}</span></div>' for k, v in tiles) + "</div>",
        "<h2>Agents</h2>", swimlanes(found),
        "<h2>Phases</h2>", bars(phase_bars, "min", "No phases."),
        "<h2>Scripts and subcommands</h2>", bars(script_bars, "s", "No workflow scripts ran."),
        "<h2>Trend across runs</h2>", trend(lines),
    ]
    return ('<!doctype html><html lang="en-GB"><head><meta charset="utf-8">'
            f"<title>Run {esc(run)}: timing</title><style>{CSS}</style></head><body><main class=\"viz-root\">"
            + "\n".join(parts) + "</main></body></html>\n")


def main(argv):
    if len(argv) < 3:
        sys.exit("Usage: timing.py <runData> <run> <session.jsonl> [<session.jsonl> ...]")
    run_data, run, paths = argv[0], argv[1], argv[2:]
    missing = [p for p in paths if not os.path.isfile(p)]
    if missing:
        sys.exit(f"No such transcript: {', '.join(missing)}")
    found = analyse(paths)
    line = line_for(run, found, skill_of(run_data, run))
    lines = record(os.path.join(run_data, "timing.jsonl"), line)
    page = os.path.join(run_data, "runs", f"{run}-timing.html")
    os.makedirs(os.path.dirname(page), exist_ok=True)
    with open(page, "w", encoding="utf-8") as f:
        f.write(render(run, found, line, lines))
    print(summary(run, found, line, lines, page))


if __name__ == "__main__":
    main(sys.argv[1:])
