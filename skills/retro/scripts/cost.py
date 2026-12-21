#!/usr/bin/env python3
"""Where a run's tokens went: one row per session and subagent, labelled by phase, written into the friction log.

Usage:
  python3 -I cost.py <runData> <run> <session id or .jsonl> [...]   # the same sessions as timing.py

Each session is labelled with the phases it ran, from <runData>/runs/<run>-implement.json (stage.py keeps them).
A `<session>=<phase>` argument labels that session itself, for a run with no state file.
A session the state doesn't list is "other" (a side or follow-up session); a run with no state, or a session it
lists without phases, is "unlabelled". Each subagent (<session-id>/subagents/*.jsonl) has its own row under its
session and counts towards that session's phase. Tokens are read the way timing.py reads them: once per message
id across every file, with uncached input counted as fresh input alongside cache writes.

A Codex session (its thread id or rollout path) is read through rollout.py: a model call is a response with a
token_usage_record, and its subagents' rollouts get ↳ rows. Codex names show a thread id's last 8 characters.

Columns: turns (model calls), fresh input, cache read, output, and the context at the first call, on average
and at the peak. Then each phase's total and share of the run, and flags: a phase over PHASE_SHARE of the run,
and a session whose average context is above the context guard's hand-off point (THRESHOLD in
hooks/context-guard.py).

It prints the table and writes it as the "## Cost" section of <runData>/runs/<run>.md, replacing that section
on a rerun.
"""

import importlib.util
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import rollout  # noqa: E402
import timing  # noqa: E402
from log import log_lock  # noqa: E402

CORE = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
CONTEXT_GUARD = os.path.join(CORE, "hooks", "context-guard.py")
PHASE_SHARE = 0.4
SECTION = re.compile(r"^## Cost\n.*?(?=^## |\Z)", re.M | re.S)


def guard_threshold():
    """The context guard's hand-off point, or None when the hook isn't there."""
    try:
        spec = importlib.util.spec_from_file_location("context_guard", CONTEXT_GUARD)
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        return guard.THRESHOLD
    except (OSError, AttributeError):
        return None


def phases_of(run_data, run):
    """{session id: label} from the run's state, or None when the run has no state."""
    try:
        with open(os.path.join(run_data, "runs", f"{run}-implement.json"), encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        return None
    ran = state.get("phases_of") or {}
    return {s: ", ".join(ran.get(s, [])) or "unlabelled" for s in state.get("sessions", [])}


def session_id(path):
    return rollout.session_of(path)


def rows(run_data, run, paths, given=None):
    """[row] in the order given, each session followed by its subagents."""
    labels = phases_of(run_data, run)
    transcripts = []
    paths = list(dict.fromkeys(paths))
    for path in paths:
        sid = session_id(path)
        label = "unlabelled" if labels is None else labels.get(sid, "other")
        label = (given or {}).get(sid, label)
        transcripts.append((path, rollout.label_of(path, True), label, True))
        for sub in rollout.subagents_of(path):
            if sub not in paths:
                transcripts.append((sub, rollout.label_of(sub, False), label, False))
    out = []
    for (path, name, label, main), tokens in zip(transcripts, timing.tokens_of([t[0] for t in transcripts])):
        calls = tokens["calls"]
        out.append(dict(tokens, name=name, phase=label, main=main, total=timing.total_of(tokens),
                        average=(tokens["cache_read"] + tokens["cache_write"]) // calls if calls else 0))
    return out


def by_phase(found):
    """[(phase, tokens)] in the order phases first appear."""
    out = {}
    for row in found:
        out[row["phase"]] = out.get(row["phase"], 0) + row["total"]
    return list(out.items())


def flags(found, threshold):
    total = sum(r["total"] for r in found) or 1
    out = [f"{phase} is {tokens / total:.0%} of the run (over {PHASE_SHARE:.0%})"
           for phase, tokens in by_phase(found) if tokens / total > PHASE_SHARE]
    if threshold is None:
        out.append(f"context guard not found at {CONTEXT_GUARD}; average context not checked")
    else:
        out += [f"{r['name']} ({r['phase']}) averaged {r['average']:,} tokens of context, above the context guard's "
                f"{threshold:,}" for r in found if r["main"] and r["average"] > threshold]
    return out


def table(found, threshold):
    total = sum(r["total"] for r in found)
    out = ["## Cost", "",
           f"{total:,} tokens over {sum(1 for r in found if r['main'])} session(s), "
           f"{sum(r['calls'] for r in found):,} turns.", "",
           "| Session | Phase | Turns | Fresh input | Cache read | Output | Context first / avg / peak |",
           "|---|---|---|---|---|---|---|"]
    for r in found:
        name = r["name"] if r["main"] else f"↳ {r['name']}"
        out.append(f"| {name} | {r['phase']} | {r['calls']:,} | {r['cache_write']:,} | {r['cache_read']:,} | "
                   f"{r['output']:,} | {r['first']:,} / {r['average']:,} / {r['peak']:,} |")
    out += ["", "| Phase | Tokens | Share |", "|---|---|---|"]
    out += [f"| {phase} | {tokens:,} | {tokens / (total or 1):.0%} |" for phase, tokens in by_phase(found)]
    out += ["", "Flags:"] + ([f"- {f}" for f in flags(found, threshold)] or ["- none"])
    return "\n".join(out) + "\n"


def write(run_data, run, section):
    path = os.path.join(run_data, "runs", f"{run}.md")
    with log_lock(path):
        text = ""
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                text = f.read()
        if SECTION.search(text):
            text = SECTION.sub(lambda _: section + "\n", text, count=1)
        else:
            text = (text.rstrip("\n") + "\n\n" if text else "") + section
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    return path


def main(argv):
    if len(argv) < 3:
        sys.exit("Usage: cost.py <runData> <run> <session id or .jsonl> [...]")
    run_data, run, args = os.path.expanduser(argv[0]), argv[1], argv[2:]
    named = [
        a.rsplit("=", 1) if "=" in a and not os.path.isfile(a) else [a, None]
        for a in args
    ]
    paths = timing.lookups.resolve_transcripts([n[0] for n in named])
    given = {session_id(p): n[1] for p, n in zip(paths, named) if n[1]}
    section = table(rows(run_data, run, paths, given), guard_threshold())
    print(section + f"\nWritten to {write(run_data, run, section)}")


if __name__ == "__main__":
    main(sys.argv[1:])
