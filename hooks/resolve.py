"""The one rule for which project, session and Claude home Jig is working with.

- Settings: `.jig/workflow.json` or `.claude/workflow.json` in the main checkout, never a linked worktree's
  copy. Two files that say the same count as one. Two that differ are a conflict: a command stops and
  shows each difference (settings_file raises Conflict); a guard uses the `.claude` file, or the other one when
  that can't be read, and returns a warning (for_guard), so a conflict never switches protection off.
- Session: `--session`, then JIG_SESSION_ID, then CLAUDE_CODE_SESSION_ID.
- Claude home: CLAUDE_HOME, or ~/.claude.

Imported by the guards and by the skills' scripts. The stage guard runs on every tool call, so nothing here
starts a subprocess: git's own files say where the main checkout is.
"""
import json
import os
import re
import shlex
import sys
from collections import namedtuple

LEGACY = os.path.join(".claude", "workflow.json")
FILES = (LEGACY, os.path.join(".jig", "workflow.json"))
SESSION_VARS = ("JIG_SESSION_ID", "CLAUDE_CODE_SESSION_ID")


class Conflict(Exception):
    """The project's two settings files differ."""


class Unreadable(ValueError):
    """No settings file can be read. The message names the file and nothing else."""


Project = namedtuple("Project", "root settings warning", defaults=(None, None, None))


def main_checkout(path):
    """The main checkout of the repository holding path, which may not exist yet; None outside one."""
    folder = os.path.realpath(path)
    while True:
        dot_git = os.path.join(folder, ".git")
        if os.path.isdir(dot_git):
            return folder
        if os.path.isfile(dot_git):
            return os.path.dirname(common_dir(folder, dot_git))
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent


def common_dir(folder, dot_git):
    with open(dot_git) as f:
        gitdir = os.path.join(folder, f.read().strip().removeprefix("gitdir:").strip())
    common = os.path.join(gitdir, "commondir")
    if os.path.isfile(common):
        with open(common) as f:
            gitdir = os.path.join(gitdir, f.read().strip())
    return os.path.realpath(gitdir)


def settings_files(root):
    """The settings files the main checkout has, the `.claude` one first."""
    return [path for path in (os.path.join(root, name) for name in FILES) if os.path.isfile(path)]


def settings_file(root):
    """The settings file a command reads, or None; raises Conflict when two differ."""
    paths = settings_files(root)
    different = differences(paths)
    if different:
        raise Conflict(f"{root} has two settings files that differ:\n{different}\n"
                       "Make them the same or delete one, then rerun.")
    return paths[0] if paths else None


def for_guard(path):
    """The Project a guard judges path by. Empty outside a repository with settings; raises Unreadable when no
    settings file can be read."""
    root = main_checkout(path)
    paths = settings_files(root) if root else []
    if not paths:
        return Project()
    different = differences(paths)
    used = next((p for p in paths if read(p) is not None), None)
    if used is None:
        raise Unreadable(f"{paths[0]} can't be read as a JSON object")
    warning = different and (f"Jig: {root} has two settings files that differ. Using {os.path.relpath(used, root)} "
                             f"until they are the same or one is deleted; Jig's commands stop until then.\n{different}")
    return Project(root, read(used), warning or None)


def read(path):
    """The settings in a file, or None when it can't be read as a JSON object."""
    try:
        with open(path) as f:
            settings = json.load(f)
    except (OSError, ValueError):
        return None
    return settings if isinstance(settings, dict) else None


def differences(paths):
    """One line per setting the two files disagree on; empty when there is one file or they agree."""
    if len(paths) < 2:
        return ""
    unreadable = [f"- {name} can't be read as a JSON object" for name, path in zip(FILES, paths) if read(path) is None]
    if unreadable:
        return "\n".join(unreadable)
    legacy, neutral = (flat(read(path)) for path in paths)
    return "\n".join(difference(key, legacy.get(key), neutral.get(key))
                     for key in sorted({*legacy, *neutral}) if legacy.get(key) != neutral.get(key))


def difference(key, legacy, neutral):
    if legacy is None:
        return f"- {key}: only .jig has it ({neutral})"
    if neutral is None:
        return f"- {key}: only .claude has it ({legacy})"
    return f"- {key}: .claude has {legacy}, .jig has {neutral}"


def flat(settings, prefix=""):
    """{dotted key: its value as JSON}, so `true` and 1 stay different."""
    out = {}
    for key, value in settings.items():
        if isinstance(value, dict) and value:
            out.update(flat(value, f"{prefix}{key}."))
        else:
            out[prefix + key] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return out


def run_data(root, settings):
    """The project's run data folder, or None when it isn't set."""
    folder = settings.get("runData")
    return os.path.join(root, os.path.expanduser(folder)) if folder else None


def run_worktree(root, folder, run, name):
    """Where a run's worktree for name goes: in folder (the worktreeFolder setting), else in <root>-worktrees.
    `jig claim` follows the same rule (Settings::worktrees in src/repo)."""
    folder = os.path.join(root, os.path.expanduser(folder)) if folder else f"{root}-worktrees"
    return os.path.join(folder, f"{run}-{re.sub(r'[^A-Za-z0-9._-]', '-', name)}")


def made_before(listing, path, branch):
    """Where the worktree meant for path already is, from `git worktree list --porcelain`: one of the same name on
    the same branch, made before the worktreeFolder setting changed. Else path."""
    found = re.findall(rf"^worktree (.+)\nHEAD .+\nbranch refs/heads/{re.escape(branch)}$", listing, re.M)
    return next((p for p in found if os.path.basename(p) == os.path.basename(path)), path)


def session_id(explicit=None):
    """This session's id: explicit (a --session flag) when given, else the first variable set, else None.
    Raises ValueError on an id the guards could never match, since it also names the session's marker file."""
    source, session = "--session", explicit
    if explicit is None:
        source, session = next(((name, os.environ[name]) for name in SESSION_VARS if os.environ.get(name)), (None, None))
    if source and not re.fullmatch(r"[A-Za-z0-9._-]+", session):
        raise ValueError(f"{source} is '{session}', not a session id: use letters, digits, dot, dash or underscore")
    return session


def command_session(explicit=None, required=False):
    """session_id for a command: a bad id, or none when one is required, stops it with the reason."""
    try:
        session = session_id(explicit)
    except ValueError as e:
        sys.exit(str(e))
    if required and not session:
        sys.exit(f"no session id: {' and '.join(SESSION_VARS)} are unset; pass --session <id>")
    return session


def take_session(argv):
    """(this command's session, argv without its --session). A command after `--` keeps its own flag."""
    end = argv.index("--") if "--" in argv else len(argv)
    if "--session" not in argv[:end]:
        return command_session(), argv
    i = argv.index("--session")
    if i + 1 == end:
        sys.exit("--session needs an id")
    return command_session(argv[i + 1]), argv[:i] + argv[i + 2:]


def claude_home():
    return os.environ.get("CLAUDE_HOME") or os.path.expanduser("~/.claude")


def shown_home():
    """The Claude home as printed for a reader: ~/.claude when that is the one in use."""
    home = os.path.abspath(claude_home())
    return "~/.claude" if os.path.realpath(home) == os.path.realpath(os.path.expanduser("~/.claude")) else home


def script(skill, name):
    """An installed skill's script as a shell command names it, safe to paste."""
    path = f"{shown_home()}/skills/{skill}/scripts/{name}"
    return path if path.startswith("~/") else shlex.quote(path)
