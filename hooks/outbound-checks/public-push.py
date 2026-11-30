"""Outbound check (loaded by outbound-guard): deny a push to a public repository that adds a denylisted word.

The denylist is outbound-denylist.txt at the root of each pack listed in <claude home>/workflow-packs
(<claude home> is $CLAUDE_HOME or ~/.claude), one word or phrase per line, # for comment lines, so
the names stay in the private pack. A word matches in any case unless a letter or digit touches it,
so acme_api matches acme but acmeapi doesn't. It scans the paths and added lines of every local
branch's commits that no remote has yet. The deny names the files with the words masked, so the
transcript doesn't repeat them. Silent with no denylist, or when gh can't confirm the repository is public.
"""
import os
import re
import shlex
import subprocess

PUSH = re.compile(r"^git(\s+(-C|-c)\s+\S+|\s+--[\w-]+(=\S+)?)*\s+push\b")
GIT_DIR = re.compile(r"\s-C\s+(\S+)")


def denylist():
    home = os.environ.get("CLAUDE_HOME") or os.path.expanduser("~/.claude")
    try:
        with open(os.path.join(home, "workflow-packs")) as f:
            packs = [os.path.expanduser(line.strip()) for line in f if line.strip()]
    except OSError:
        return []
    words = []
    for pack in packs:
        try:
            with open(os.path.join(pack, "outbound-denylist.txt")) as f:
                words += [line.strip() for line in f if line.strip() and not line.lstrip().startswith("#")]
        except OSError:
            pass
    return words


def push_dir(command, cwd):
    """The folder the command's git push runs in, or None if it doesn't push."""
    here = cwd
    for part in re.split(r"&&|\|\||;|\||\n", command):
        part = re.sub(r"^(\w+=\S*\s+)+", "", part.strip().lstrip("(").strip())
        if part.startswith("cd "):
            args = shlex.split(part)
            if len(args) == 2:
                here = os.path.join(here, os.path.expanduser(args[1]))
        elif PUSH.search(part):
            target = GIT_DIR.search(part)
            return os.path.join(here, target.group(1).strip("'\"")) if target else here
    return None


def stdout(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=4).stdout


def is_public(repo):
    try:
        return stdout(["gh", "repo", "view", "--json", "visibility", "-q", ".visibility"], repo).strip() == "PUBLIC"
    except (OSError, subprocess.SubprocessError):
        return False


def unpushed_files(repo, pattern):
    """Paths of unpushed files whose path or added lines match the pattern."""
    diff = stdout(["git", "-c", "core.quotePath=false", "log", "-p", "--unified=0", "--format=", "--no-color",
                   "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/", "--branches", "--not", "--remotes"], repo)
    files, current, in_header = set(), None, False
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            current, in_header = None, True
        elif in_header and line.startswith("+++ "):
            path = line[4:].strip('"')
            current = path[2:] if path.startswith("b/") else None
            in_header = False
            if current and pattern.search(current):
                files.add(current)
        elif not in_header and line.startswith("+") and current and pattern.search(line[1:]):
            files.add(current)
    return sorted(files)


def check(text, cwd):
    words = denylist()
    repo = push_dir(text, cwd) if words and cwd else None
    if not repo or not is_public(repo):
        return None
    pattern = re.compile(r"(?<![^\W_])(" + "|".join(re.escape(w) for w in words) + r")(?![^\W_])", re.I)
    files = unpushed_files(repo, pattern)
    if not files:
        return None
    named = ", ".join(pattern.sub("***", f) for f in files)
    return (f"This push to a public repository adds a word from your pack's outbound denylist in: {named}. "
            "Redact it, amend the commits, then push again.")
