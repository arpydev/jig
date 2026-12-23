#!/usr/bin/env python3
"""Run the retro's reports for one run, oldest session first.

Usage: python3 -I run-stats.py <runData> <run> [<session id or .jsonl>[=<phase>] ...]

Time and tokens come from the stats a stage end saved (stage_stats.py), or from the transcript of a session with none.
Lookups come only from transcripts, and one that is gone is named.
With no sessions, it takes them from `sessions` in <runData>/runs/<run>-state.json, which a spec run keeps.
A `=<phase>` label reaches only cost.py, which uses it for a run with no state file.
"""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cost  # noqa: E402
import lookups  # noqa: E402
import stage_stats  # noqa: E402
import timing  # noqa: E402


def sessions_of(run_data, run):
    path = run_data / "runs" / f"{run}-state.json"
    try:
        sessions = json.loads(path.read_text(encoding="utf-8"))["sessions"]
    except (OSError, ValueError, KeyError, TypeError):
        sessions = None
    if not sessions:
        sys.exit(f"No sessions to read in {path}: pass the session ids or transcript paths")
    return sessions


def without_phase(session):
    if "=" in session and not Path(session).is_file():
        return session.rsplit("=", 1)[0]
    return session


def run_stats(argv):
    unlabelled = [*argv[:2], *map(without_phase, argv[2:])]
    report_lookups(*argv[:2], unlabelled[2:])
    timing.main(unlabelled)
    cost.main(argv)


def report_lookups(run_data, run, sessions):
    gone = stage_stats.without_transcript(Path(run_data).expanduser(), run, sessions)
    kept = [s for s in sessions if s not in gone]
    if kept:
        lookups.main(kept)
    if gone:
        print(f"Lookups: not available for {', '.join(gone)} (no transcript)")
        print("Code index trial: nothing recorded, as a transcript is gone")
    else:
        lookups.main(["--record", run_data, run, *sessions])


ARTIFACT_SUFFIXES = (
    "-plan",
    "-handoff",
    "-agents",
    "-decisions",
    "-report",
    "-pr",
    "-grade",
    "-review",
    "-e2e",
)


def report_pruning(run_data, run):
    skill = timing.skill_of(run_data, run)
    if not skill or skill.startswith("<"):
        print(
            f"Warning: {run} has no usable Skill: line, skipping pruning check",
            file=sys.stderr,
        )
        return

    retros_held = 1
    for path in (run_data / "runs").glob("*.md"):
        if (
            path.stem == run
            or not path.is_file()
            or timing.skill_of(run_data, path.stem) != skill
        ):
            continue
        with path.open(encoding="utf-8") as log:
            lines = [line.rstrip() for line in log]
        if path.stem.endswith(ARTIFACT_SUFFIXES):
            header = next((line for line in lines if line), "")
            if header.startswith(f"# {path.stem}:"):
                header = next((line for line in lines[1:] if line), "")
            if not header.startswith(("Started:", "Sessions:", "Skill:")):
                continue
            if "## Friction log" not in lines:
                continue
        if "## Cost" in lines:
            retros_held += 1
    if retros_held % 5 == 0:
        print("pruning due")


def main(argv):
    if len(argv) < 2:
        sys.exit("Usage: run-stats.py <runData> <run> [<session id or .jsonl> ...]")
    for arg in argv:
        if arg.startswith("--"):
            sys.exit(f"Unexpected option: {arg}")
    run_data = Path(argv[0]).expanduser()
    run_stats(argv if argv[2:] else [*argv, *sessions_of(run_data, argv[1])])
    report_pruning(run_data, argv[1])


if __name__ == "__main__":
    main(sys.argv[1:])
