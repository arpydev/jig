"""The retro branches a run's `stage.py finish` waits for, in the core and the installed packs. Imported by
stage.py; not run on its own.
"""
import os
import subprocess

import resolve

SKILLS = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))


def retro_repos():
    core = os.environ.get("WORKFLOW_CORE") or os.path.dirname(SKILLS)
    record = os.path.join(resolve.claude_home(), "workflow-packs")
    packs = []
    if os.path.exists(record):
        with open(record) as f:
            packs = [line.strip() for line in f if line.strip()]
    return [core, *packs]


def retro_snapshot():
    """Per core or pack repository: its unmerged retro branches, the main they're measured against, and
    how far local main is ahead of origin/main."""
    snap = {}
    for repo in retro_repos():
        git = ["git", "-C", repo]
        if subprocess.run([*git, "rev-parse", "--git-dir"], capture_output=True).returncode:
            continue
        has_origin = not subprocess.run([*git, "rev-parse", "--verify", "-q", "origin/main"], capture_output=True).returncode
        main = "origin/main" if has_origin else "main"
        r = subprocess.run([*git, "for-each-ref", "--format=%(refname:short)", "--no-merged", main,
                            "refs/heads/claude/retro-*", "refs/remotes/origin/claude/retro-*"],
                           capture_output=True, text=True)
        ahead = 0
        if has_origin:
            count = subprocess.run([*git, "rev-list", "--count", "origin/main..main"],
                                   capture_output=True, text=True).stdout.strip()
            ahead = int(count) if count.isdigit() else 0
        snap[repo] = {"main": main, "branches": r.stdout.split(), "ahead": ahead}
    return snap


def unmerged_retro_branches(state):
    """What this run's retro left unmerged: branches it created and main's growth, measured against the
    snapshot from its first start. A run with no snapshot checks only branches named after its ticket."""
    baseline = state.get("retro_baseline")
    ticket = state["run"].lower()
    out = []
    for repo, now in retro_snapshot().items():
        before = (baseline or {}).get(repo, {"branches": [], "ahead": 0})
        for b in now["branches"]:
            new = b not in before["branches"] if baseline is not None else ticket in b.lower()
            if new:
                out.append(f"{repo}: {b} (not in {now['main']})")
        if baseline is not None and now["ahead"] > before["ahead"]:
            out.append(f"{repo}: main is {now['ahead']} commit(s) ahead of origin/main "
                       f"({before['ahead']} when the run started)")
    return out
