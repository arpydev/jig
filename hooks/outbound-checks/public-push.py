"""Outbound check (loaded by outbound-guard): deny a push or GitHub write outside the workplace that adds a denylisted word.

The denylist is outbound-denylist.txt at the root of each pack listed in <claude home>/workflow-packs
(<claude home> is $CLAUDE_HOME or ~/.claude), one word or phrase per line, # for comment lines, so
the names stay in the private pack. A word matches in any case unless a letter or digit touches it,
so acme_api matches acme but acmeapi doesn't. A line starting with = matches only in its exact case,
for a name that is also a common word: =Bridge denies Bridge but lets a library's bridge() through.

Which repositories are checked: when a pack lists its owners (GitHub, Bitbucket or GitLab) in outbound-owners.txt (same
format), every repository whose owner isn't listed, public or private, or whose owner can't be read
from its remote URL. With no owners listed, only repositories gh confirms are public.

A push scans the paths, added lines and commit messages of every local branch's commits that no
remote has yet, and the names of the branches holding them. A gh pr, issue, release or api write
scans the command and any file it sends with --body-file, -F or --input. The deny masks the words,
so the transcript doesn't repeat them. Silent with no denylist.
"""
import os
import re
import shlex
import subprocess

import claude_events

PUSH = re.compile(r"^git(\s+(-C|-c)\s+\S+|\s+--[\w-]+(=\S+)?)*\s+push\b")
GH_WRITE = re.compile(r"^gh\s+(pr|issue|release|api)\b")
GIT_DIR = re.compile(r"\s-C\s+(\S+)")
SLUG = re.compile(r"(?:github\.com|bitbucket\.org|gitlab\.com)[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?/?$")


def pack_lines(name):
    """Non-comment lines of the named file across every installed pack."""
    home = os.environ.get("CLAUDE_HOME") or os.path.expanduser("~/.claude")
    try:
        with open(os.path.join(home, "workflow-packs")) as f:
            packs = [os.path.expanduser(line.strip()) for line in f if line.strip()]
    except OSError:
        return []
    lines = []
    for pack in packs:
        try:
            with open(os.path.join(pack, name)) as f:
                lines += [line.strip() for line in f if line.strip() and not line.lstrip().startswith("#")]
        except OSError:
            pass
    return lines


def segments(command, cwd):
    """(folder, segment) for each command segment, following cd."""
    here = cwd
    for part in re.split(r"&&|\|\||;|\||\n", command):
        part = re.sub(r"^(\w+=\S*\s+)+", "", part.strip().lstrip("(").strip())
        if part.startswith("cd "):
            args = shlex.split(part)
            if len(args) == 2:
                here = os.path.join(here, os.path.expanduser(args[1]))
        elif part:
            yield here, part


def push_target(command, cwd):
    """(folder, remote) the command's git push runs against, or None if it doesn't push."""
    for here, part in segments(command, cwd):
        for text, where in reversed(list(claude_events.git_readings(part, here))):
            if PUSH.search(text):
                target = GIT_DIR.search(text)
                folder = os.path.join(where, target.group(1).strip("'\"")) if target else where
                args = [a for a in shlex.split(text.split(" push", 1)[1]) if not a.startswith("-")]
                return folder, (args[0] if args else "origin")
    return None


def stdout(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=4).stdout


def remote_slug(folder, remote):
    """owner/name of the remote on GitHub, Bitbucket or GitLab, or None."""
    try:
        url = stdout(["git", "remote", "get-url", remote], folder).strip()
    except (OSError, subprocess.SubprocessError):
        return None
    match = SLUG.search(url)
    return f"{match.group(1)}/{match.group(2)}" if match else None


def is_public(slug, cwd):
    args = ["gh", "repo", "view", *([slug] if slug else []), "--json", "visibility", "-q", ".visibility"]
    try:
        return stdout(args, cwd).strip() == "PUBLIC"
    except (OSError, subprocess.SubprocessError):
        return False


def outside_workplace(slug, cwd):
    owners = {o.lower() for o in pack_lines("outbound-owners.txt")}
    if owners:
        return not slug or slug.split("/")[0].lower() not in owners
    return is_public(slug, cwd)


def unpushed_hits(repo, pattern):
    """Paths, commit messages and branch names of unpushed commits that match the pattern."""
    unpushed = ["--branches", "--not", "--remotes"]
    diff = stdout(["git", "-c", "core.quotePath=false", "log", "-p", "--unified=0", "--format=", "--no-color",
                   "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/", *unpushed], repo)
    hits, current, in_header = set(), None, False
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            current, in_header = None, True
        elif in_header and line.startswith("+++ "):
            path = line[4:].strip('"')
            current = path[2:] if path.startswith("b/") else None
            in_header = False
            if current and pattern.search(current):
                hits.add(current)
        elif not in_header and line.startswith("+") and current and pattern.search(line[1:]):
            hits.add(current)
    if pattern.search(stdout(["git", "log", "--format=%B", *unpushed], repo)):
        hits.add("a commit message")
    for refs in stdout(["git", "log", "--format=%D", *unpushed], repo).splitlines():
        for ref in refs.replace("HEAD -> ", "").split(", "):
            if ref and pattern.search(ref):
                hits.add(f"branch {ref}")
    return sorted(hits)


def gh_slug(args, here):
    """owner/name a gh write targets: --repo/-R, a repos/OWNER/NAME api path, else the folder's origin."""
    for i, arg in enumerate(args):
        if arg in ("-R", "--repo") and i + 1 < len(args):
            return args[i + 1]
        if arg.startswith("--repo="):
            return arg.split("=", 1)[1]
        match = re.match(r"^/?repos/([^/]+)/([^/?]+)", arg)
        if args[1] == "api" and match:
            return f"{match.group(1)}/{match.group(2)}"
    return remote_slug(here, "origin")


def sent_files(args, here):
    """Contents of the files a gh write sends."""
    texts = []
    for flag, value in zip(args, args[1:]):
        if flag in ("--body-file", "-F", "--input"):
            try:
                with open(os.path.join(here, os.path.expanduser(value))) as f:
                    texts.append(f.read())
            except (OSError, UnicodeDecodeError):
                pass
    return texts


def word_pattern(word):
    """A denylist line as a regex: =Word matches only in that exact case, anything else in any case."""
    return f"(?-i:{re.escape(word[1:])})" if word.startswith("=") else re.escape(word)


def check(text, cwd):
    words = pack_lines("outbound-denylist.txt")
    if not words or not cwd:
        return None
    pattern = re.compile(r"(?<![^\W_])(" + "|".join(word_pattern(w) for w in words) + r")(?![^\W_])", re.I)
    target = push_target(text, cwd)
    if target:
        folder, remote = target
        hits = unpushed_hits(folder, pattern) if outside_workplace(remote_slug(folder, remote), folder) else []
        if hits:
            named = ", ".join(pattern.sub("***", h) for h in hits)
            return (f"This push outside the workplace adds a word from your pack's outbound denylist in: {named}. "
                    "Redact it, amend the commits, then push again.")
    for here, part in segments(text, cwd):
        if not GH_WRITE.search(part):
            continue
        try:
            args = shlex.split(part)
        except ValueError:
            args = part.split()
        if any(pattern.search(t) for t in [part, *sent_files(args, here)]) and outside_workplace(gh_slug(args, here), here):
            return ("This GitHub write outside the workplace has a word from your pack's outbound denylist in its "
                    "title, body or a file it sends. Redact it, then try again.")
    return None
