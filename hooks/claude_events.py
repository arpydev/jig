"""Claude Code's side of a guard: read its hook event, read the git commands in it, print the answer.

The run and stage guards are `jig guard`, which has its own reading of an event in src/hosts/claude. This is
for the guards still in Python.

guarded() runs a guard so that a failure never breaks the session: the call goes ahead with no answer, and
<claude home>/guard-errors.log gets one line naming the guard, the kind of error and where it happened. The
line leaves out the error's own message, which can quote a prompt or a command. A repository without settings
is not a failure.
"""
import json
import os
import re
import shlex
import sys
from datetime import datetime, timezone

import resolve

VALUE = r"""(?:\\.|'[^']*'|"(?:\\.|[^"\\])*"|[^\s'"\\])+"""
GIT_OPTIONS = re.compile(rf"^git((?:\s+-[Cc]\s+{VALUE}|\s+--[\w-]+(?:={VALUE})?)*)(?=\s)")
SUBCOMMAND = re.compile(rf"\s+({VALUE})")
CD = re.compile(rf"cd\s+({VALUE}|\S+)")
LOG_MAX_BYTES = 64_000


class Malformed(ValueError):
    """The hook's input isn't an event."""


def read():
    """The event on stdin."""
    try:
        event = json.load(sys.stdin)
    except ValueError:
        raise Malformed("the event isn't JSON") from None
    if not isinstance(event, dict):
        raise Malformed("the event isn't a JSON object")
    return event


def unquoted(value):
    """The value the shell passes on for a word, or the word without its outer quotes when one is left open."""
    try:
        return "".join(shlex.split(value))
    except ValueError:
        return value.strip("'\"")


def cd_folder(command, folder):
    """The folder the shell is in after command, run in folder: another one only when it is a plain `cd`."""
    found = CD.fullmatch(command)
    return os.path.join(folder, os.path.expanduser(unquoted(found[1]))) if found else folder


def git_folder(options, folder):
    """The folder git works in, given the options before its command and the folder it is run from."""
    for flag, value in re.findall(rf"\s(-[Cc])\s+({VALUE})", options):
        if flag == "-C":
            folder = os.path.join(folder, os.path.expanduser(unquoted(value)))
    return folder


def git_readings(command, folder):
    """Yield (command, folder) as written and, when git's options or its subcommand have a quote or a backslash, once
    more without the options and those quotes, beside the folder the options name. A guard asks about both, so neither
    a value with a space nor a quoted `push` can hide the command."""
    yield command, folder
    found = GIT_OPTIONS.match(command)
    if not found:
        return
    written = command[found.end():]
    plain = SUBCOMMAND.sub(lambda word: " " + unquoted(word[1]), written, count=1)
    if plain != written or re.search(r"['\"\\]", found[1]):
        yield "git" + plain, git_folder(found[1], folder)


def answer(event, decision, reason, warning):
    """Print a guard's answer: its decision when it has one, and the settings warning beside it."""
    out = {"systemMessage": warning} if warning else {}
    if decision:
        out["hookSpecificOutput"] = {"hookEventName": event, "permissionDecision": decision,
                                     "permissionDecisionReason": reason}
    if out:
        print(json.dumps(out))


def guarded(guard, main, catch=Exception):
    """Run a guard's main; on an error in catch, note it and let the call go ahead."""
    try:
        main()
    except catch as error:
        note(guard, error)


def note(guard, error, part=""):
    """Log that a guard, or the named part of it, gave no answer. A log that can't be written changes nothing."""
    try:
        _log(guard, error, part)
    except Exception:
        pass


def _log(guard, error, part):
    own, where, step = os.path.dirname(os.path.realpath(__file__)), "unknown", error.__traceback__
    while step:
        file = os.path.realpath(step.tb_frame.f_code.co_filename)
        if os.path.dirname(file) == own:
            where = f"{os.path.basename(file)}:{step.tb_lineno}"
        step = step.tb_next
    ours = f": {error}" if isinstance(error, (Malformed, resolve.Unreadable)) else ""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    path = os.path.join(resolve.claude_home(), "guard-errors.log")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    full = os.path.exists(path) and os.path.getsize(path) > LOG_MAX_BYTES
    with open(path, "w" if full else "a", encoding="utf-8") as f:
        f.write(f"{now} {guard} gave no answer: {part}{type(error).__name__} at {where}{ours}\n")
