#!/usr/bin/env python3
"""The developer's unfinished jobs: one table so nothing started is forgotten when they move on.

The table is ~/.jig/runs/jobs.md (JIG_RUNS_ROOT moves the root, JIG_JOBS the file). Each row: job, state
(where it got to), next step, where (`<repo path>:<branch>`, a PR, a ticket or a session), started, last
touched, and the prose to cut once it lands (for a transition). Unfinished implement runs are not copied
in: they are read from the runs folders (<root>/*/runs and the session repository's runData), as state
files with no `finished`.

  jobs.py add "<job>" --next "<step>" [--where W] [--state S] [--cut "<prose>"]
  jobs.py update "<job>" [--next] [--where] [--state] [--cut]     sets last touched to today
  jobs.py done "<job>"                                             removes the row; prints its prose to cut
  jobs.py list                                                     the rows and unfinished runs
  jobs.py check                                                    list, plus rows to close: a `<repo>:<branch>`
                                                                   whose branch has merged or is gone, and
                                                                   rows untouched for 14 days
  jobs.py remind                                                   SessionStart hook: the same, as context

Never blocks: remind and check exit 0 whatever happens.
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
from datetime import date

COLUMNS = ["Job", "State", "Next", "Where", "Started", "Touched", "Cut when done"]
STALE_DAYS = 14
HEADER = "# Unfinished jobs\n\nKept by jobs.py; edit with it, not by hand.\n\n"


def root():
    return os.environ.get("JIG_RUNS_ROOT") or os.path.expanduser("~/.jig/runs")


def path():
    return os.environ.get("JIG_JOBS") or os.path.join(root(), "jobs.md")


def cell(text):
    return (text or "").replace("|", "/").replace("\n", " ").strip()


def read():
    try:
        with open(path()) as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    rows = []
    for line in lines:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not line.startswith("|") or cells[0] in ("Job", "") or set(cells[0]) <= set("-: "):
            continue
        rows.append(dict(zip(COLUMNS, cells + [""] * (len(COLUMNS) - len(cells)))))
    return rows


def write(rows):
    os.makedirs(os.path.dirname(path()), exist_ok=True)
    out = [HEADER + "| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    out += ["| " + " | ".join(cell(r.get(c)) for c in COLUMNS) + " |" for r in rows]
    tmp = path() + ".tmp"
    with open(tmp, "w") as f:
        f.write("\n".join(out) + "\n")
    os.replace(tmp, path())


def find(rows, job):
    for r in rows:
        if r["Job"] == cell(job):
            return r
    sys.exit(f"jobs.py: no job named '{job}'; `jobs.py list` shows them")


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=5)


def branch_problem(where):
    """'merged' or 'gone' for a `<repo path>:<branch>` whose branch has landed or vanished, else None."""
    m = re.fullmatch(r"(/[^:]+):(\S+)", where or "")
    if not m or git(m[1], "rev-parse", "--git-dir").returncode:
        return None
    repo, branch = m[1], m[2]
    if git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{branch}").returncode:
        return "gone"
    main = "origin/main" if not git(repo, "rev-parse", "--verify", "-q", "origin/main").returncode else "main"
    if branch != main.split("/")[-1] and not git(repo, "merge-base", "--is-ancestor", branch, main).returncode:
        return "merged"
    return None


def runs_dirs(cwd=None):
    dirs = set(glob.glob(os.path.join(root(), "*", "runs")))
    settings = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))),
                            "skills", "setup-workflow", "scripts", "settings.py")
    if cwd and os.path.exists(settings):
        r = subprocess.run([sys.executable, "-I", settings, "get", "runData", "--repo", cwd],
                           capture_output=True, text=True, timeout=5)
        top = subprocess.run([sys.executable, "-I", settings, "path", "--repo", cwd],
                             capture_output=True, text=True, timeout=5)
        if not r.returncode and not top.returncode:
            data = os.path.expanduser(r.stdout.strip())
            main = os.path.dirname(os.path.dirname(top.stdout.strip()))
            dirs.add(os.path.join(data if os.path.isabs(data) else os.path.join(main, data), "runs"))
    return sorted({os.path.realpath(d) for d in dirs if os.path.isdir(d)})


def open_runs(cwd=None):
    out = []
    for d in runs_dirs(cwd):
        for f in sorted(glob.glob(os.path.join(d, "*-implement.json"))):
            try:
                with open(f) as fh:
                    s = json.load(fh)
            except (OSError, ValueError):
                continue
            if not s.get("finished"):
                owner = s.get("owner") or {}
                who = ""
                if owner.get("host"):
                    where = f"{owner['branch']} ({owner['worktree']})" if owner.get("branch") else "main checkout"
                    who = f", owner {owner['host']} on {where}"
                out.append(f"run {s.get('run') or os.path.basename(f)[:-15]} at its {s.get('phase', '?')} phase{who} "
                           f"(stage.py start resumes it; finish closes it)")
    return out


def flags(rows, today=None):
    today = today or date.today()
    out = []
    for r in rows:
        problem = branch_problem(r["Where"])
        cut = f"; cut this prose now: {r['Cut when done']}" if r["Cut when done"] else ""
        if problem == "merged":
            out.append(f"'{r['Job']}': its branch has merged, so close it with `jobs.py done`{cut}")
        elif problem == "gone":
            out.append(f"'{r['Job']}': its branch is gone; close it if the work landed{cut}")
        try:
            age = (today - date.fromisoformat(r["Touched"])).days
        except ValueError:
            age = 0
        if age >= STALE_DAYS:
            out.append(f"'{r['Job']}': untouched for {age} days; do it, update it or drop it")
    return out


def summary(rows, runs, flagged=None):
    lines = [f"- {r['Job']}: {r['State'] or 'started'} at {r['Where'] or '?'}; next: {r['Next']}" for r in rows]
    lines += [f"- {x}" for x in runs]
    if not lines:
        return ""
    text = f"{len(lines)} unfinished job(s) (jobs.py list):\n" + "\n".join(lines)
    if flagged:
        text += "\nTo close or chase:\n" + "\n".join(f"- {x}" for x in flagged)
    return text


def main(argv):
    p = argparse.ArgumentParser(prog="jobs.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["add", "update", "done", "list", "check", "remind"])
    p.add_argument("job", nargs="?")
    for flag in ("next", "where", "state", "cut"):
        p.add_argument(f"--{flag}")
    p.add_argument("--repo", default=os.getcwd())
    a = p.parse_args(argv)
    rows, today = read(), date.today().isoformat()
    if a.command in ("add", "update", "done") and not (a.job or "").strip():
        sys.exit(f"jobs.py: {a.command} takes the job's name")
    if a.command == "add":
        if any(r["Job"] == cell(a.job) for r in rows):
            sys.exit(f"jobs.py: '{a.job}' is already a job; use update")
        if not a.next:
            sys.exit("jobs.py: add needs --next, the step that moves the job on")
        rows.append({"Job": a.job, "State": a.state, "Next": a.next, "Where": a.where, "Started": today,
                     "Touched": today, "Cut when done": a.cut})
        write(rows)
        print(f"added '{cell(a.job)}'")
    elif a.command == "update":
        r = find(rows, a.job)
        for col, val in (("State", a.state), ("Next", a.next), ("Where", a.where), ("Cut when done", a.cut)):
            if val is not None:
                r[col] = val
        r["Touched"] = today
        write(rows)
        print(f"updated '{r['Job']}'")
    elif a.command == "done":
        r = find(rows, a.job)
        write([x for x in rows if x is not r])
        print(f"closed '{r['Job']}'" + (f". Cut this prose now: {r['Cut when done']}" if r["Cut when done"] else ""))
    elif a.command == "list":
        print(summary(rows, open_runs(a.repo)) or "No unfinished jobs.")
    else:
        try:
            text = summary(rows, open_runs(a.repo), flags(rows))
        except Exception as e:
            text = f"jobs.py couldn't check the jobs table ({e})."
        if a.command == "check":
            print(text or "No unfinished jobs.")
        elif text:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext":
                  "Raise these with the developer early in the session:\n" + text}}))
    return 0


def hook():
    """SessionStart: the payload's cwd decides which repository's runs are read; never fails the session."""
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        cwd = payload.get("cwd") if isinstance(payload, dict) else None
        main(["remind"] + (["--repo", cwd] if cwd else []))
    except BaseException:
        pass
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["remind"]:
        sys.exit(hook())
    sys.exit(main(sys.argv[1:]))
