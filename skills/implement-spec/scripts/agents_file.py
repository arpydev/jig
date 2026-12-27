"""<spec>-agents.md, written from a spec run's state each time drive.py saves it. Imported; not run on its own."""
import resolve


def write(run):
    s = run.state
    lines = [f"# {run.spec}: implementer agents", "",
             f"Written by `drive.py` from `{run.spec}-state.json`. Integration branch `{s['branch']}`, "
             f"cut from `{s['base']}` at {s['baseCommit'][:7]}.", "",
             f"Orchestrating sessions: {', '.join(s['sessions']) or 'not recorded'}. Transcripts are in "
             f"`{resolve.shown_home()}/projects/<project>/<session-id>/subagents/agent-<agent-id>.jsonl`.", "",
             "| Ticket | Branch | Agent IDs | Base | Status | Merged |", "|---|---|---|---|---|---|"]
    for tid, t in s["tickets"].items():
        lines.append(f"| {tid} {t['title']} | {t.get('branch') or ''} | {', '.join(t['agents'])} | "
                     f"{(t.get('baseCommit') or '')[:7]} | {t['status']} | {(t.get('merged') or '')[:7]} |")
    if s["work"]:
        lines += ["", "Other work (not a ticket):", "", "| Work | Agent ID |", "|---|---|"]
        lines += [f"| {w['label']} | {w['agent']} |" for w in s["work"]]
    with open(run.file("agents.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
