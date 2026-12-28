"""The facts a run records about itself, added to its state by stage.py and drive.py: `jigVersions` (each with the
phase it began at), `taskKind`, `title`, `startedAt`, `finishedAt`, `startCommit`, `endCommit` and `settings`. All are
optional: a run saved before them reads as not recorded. Imported; not run on its own.
"""
import subprocess
import unicodedata
from datetime import datetime, timezone

import jig
import resolve

KINDS = ("feature", "fix", "refactor", "docs", "chore")
TITLE_LIMIT = 200


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def is_one_line(text):
    """Joiners and non-breaking spaces are text; control characters, line breaks and undecoded bytes aren't."""
    return not any(unicodedata.category(char) in ("Cc", "Cs", "Zl", "Zp") for char in text)


def problem_with(kind, title):
    """Why the kind or title can't be saved, or None. Either may be absent."""
    if kind is not None and kind not in KINDS:
        return f"'{kind}' is not a kind of task: use one of {', '.join(KINDS)}"
    title_is_bad = title is not None and not (is_one_line(title.strip()) and 0 < len(title.strip()) <= TITLE_LIMIT)
    if title_is_bad:
        return f"the title is one line of text, at most {TITLE_LIMIT} characters"
    return None


def refuse(kind, title, fail):
    problem = problem_with(kind, title)
    if problem:
        fail(problem)


def require(kind, title, fail):
    """A spec run has no later gate to ask for them, so it can't start without both."""
    if kind is None or title is None:
        fail(f"`start` needs --kind ({', '.join(KINDS)}) and --title, as the developer confirmed them")
    refuse(kind, title, fail)


def describe(state, kind, title):
    if kind is not None:
        state["taskKind"] = kind
    if title is not None:
        state["title"] = title.strip()


def begin(state, main):
    """What only a new run records."""
    state["startedAt"] = now()
    state["jigVersions"] = []
    path = resolve.settings_file(main)
    settings = resolve.read(path) if path else None
    if settings is not None:
        state["settings"] = settings


def begin_spec(run, kind, title):
    begin(run.state, run.main)
    describe(run.state, kind, title)
    at_stage(run)


def at_stage(run):
    """A spec run's phase is its first step still pending."""
    pending = [name for name, step in run.state["steps"].items() if step["state"] == "pending"]
    note_version(run.state, run.repo, pending[0] if pending else "retro")
    note_commits(run.state, run.main, run.state["branch"], run.state["base"])


def after_step(run, step):
    at_stage(run)
    if step == "retro":
        run.state.setdefault("finishedAt", now())


def note_version(state, repo, phase):
    version = jig.call(repo, None, "--version").stdout.strip().removeprefix("jig ")
    versions = state.get("jigVersions")
    if versions is not None and version and (not versions or versions[-1]["version"] != version):
        versions.append({"version": version, "phase": phase})


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    return "" if r.returncode else r.stdout.strip()


def default_branch(repo):
    remote = git(repo, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    if remote:
        return remote
    return "master" if not git(repo, "rev-parse", "--verify", "--quiet", "refs/heads/main") else "main"


def note_commits(state, repo, branch=None, base=None):
    """Where the run's branch left its base, and its last commit. A branch with nothing beyond the base has
    merged or not begun, so it keeps a start already recorded, and a run saved before this gets neither. A rebased
    branch no longer holds the recorded end, so that pair stays: the new one would take in other people's commits."""
    branch = branch or "HEAD"
    head = git(repo, "rev-parse", "--verify", "--quiet", f"{branch}^{{commit}}")
    point = head and git(repo, "merge-base", base or default_branch(repo), head)
    if not point:
        return
    if point == head:
        if "startCommit" in state or "startedAt" in state:
            state.setdefault("startCommit", point)
            end = state.setdefault("endCommit", head)
            if git(repo, "merge-base", end, head) == end:
                state["endCommit"] = head
        return
    state["startCommit"], state["endCommit"] = point, head
