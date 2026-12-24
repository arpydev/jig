"""Claude Code's side of a guard: read its hook event, say what the call does, print the answer.

A guard's main() reads the event here, gathers the facts, asks for a decision (policy.py for the run and stage
rules) and answers here, so the rules never see Claude's tool names or JSON.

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
try:
    import override
except Exception:
    override = None

START_SESSION = "mcp__ccd_session__start_session"
SEND_TOOLS = {"SendMessage", "mcp__ccd_session_mgmt__send_message"}
HANDOFF_TOOLS = {START_SESSION, "ToolSearch", "AskUserQuestion", "mcp__ccd_turn__wrap_up"}
GRILLS = {"grilling", "grill-with-docs"}
VALUE = r"""(?:\\.|'[^']*'|"(?:\\.|[^"\\])*"|[^\s'"\\])+"""
GIT_OPTIONS = re.compile(rf"^git((?:\s+-[Cc]\s+{VALUE}|\s+--[\w-]+(?:={VALUE})?)*)(?=\s)")
SUBCOMMAND = re.compile(rf"\s+({VALUE})")
CD = re.compile(rf"cd\s+({VALUE}|\S+)")
COMMITS = {value: re.compile(
    rf"(?:^\s*|[;&|(]\s*|\b{CD.pattern}\s*&&\s*)git((?:\s+-[Cc]\s+{value})*)\s+commit\b") for value in (r"\S+", VALUE)}
WORD = re.compile(r"""(?:'[^']*'|"[^"$`\\]*"|[^\s'"\\$`;&|<>(){}*?!\[\]#])+""")
ALONE = re.compile(rf"{WORD.pattern}(?:[ \t]+{WORD.pattern})*")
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


def git_folder(options, folder, value_is=VALUE):
    """The folder git works in, given the options before its command and the folder it is run from."""
    for flag, value in re.findall(rf"\s(-[Cc])\s+({value_is})", options):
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


def is_prompt(event):
    return event.get("hook_event_name") == "UserPromptSubmit" or "prompt" in event and "tool_name" not in event


class Call:
    """What a tool call does, as the facts policy.py decides on. A fact that doesn't apply is None or False. Each
    is worked out when asked for, so a guard fails only on input it uses."""

    def __init__(self, event):
        self.tool, self.input = event.get("tool_name", ""), event.get("tool_input") or {}
        self.folder = event.get("cwd") or os.getcwd()

    @property
    def opens(self):
        """The file a Read, Write or Edit is for."""
        if self.tool not in ("Read", "Write", "Edit"):
            return None
        return os.path.realpath(self._path(self.input.get("file_path", "")))

    @property
    def changes(self):
        """The file or notebook this writes to."""
        if self.tool not in ("Write", "Edit", "NotebookEdit"):
            return None
        return self._path(self.input.get("file_path") or self.input.get("notebook_path") or "")

    @property
    def command(self):
        """The shell command this runs, "" when it runs none."""
        return self.input.get("command", "") if self.tool == "Bash" else ""

    @property
    def commits_in(self):
        """The folders a `git commit` in this command may run in: one, unless a quoted path can be read two ways."""
        folders = []
        for value_is, pattern in COMMITS.items():
            found = pattern.search(self.command)
            if found:
                start = cd_folder(f"cd {found[1]}", self.folder) if found[1] else self.folder
                folders.append(git_folder(found[2], start, value_is))
        return list(dict.fromkeys(folders))

    @property
    def runs_stage(self):
        """It runs implement's stage.py."""
        return "implement/scripts/stage.py" in self.command

    @property
    def runs_alone(self):
        """The words of the one command this runs, each with its quotes as written, or None when the shell would do
        anything else: run a second command, redirect, expand a variable or a command, or carry on past an open quote."""
        command = self.command.strip()
        return WORD.findall(command) if ALONE.fullmatch(command) else None

    @property
    def grill(self):
        """What a grill skill is asked to grill, "" when it doesn't say."""
        if self.tool != "Skill" or self.input.get("skill", "").split(":")[-1] not in GRILLS:
            return None
        return str(self.input.get("args") or "")

    @property
    def messages_session(self):
        """It sends a message to another Claude session, not to a subagent."""
        target = self.input.get("to") or self.input.get("session_id") if self.tool in SEND_TOOLS else None
        return str(target or "").startswith("local_")

    @property
    def brief(self):
        """The brief a new session is started with."""
        return "\n".join(_texts(self.input)) if self.tool == START_SESSION else None

    @property
    def words(self):
        """Each text a brief or message carries to another session or agent."""
        return list(_texts(self.input)) if self.tool == START_SESSION or self.tool in SEND_TOOLS else None

    @property
    def offers_session(self):
        """It is part of offering the developer a fresh session."""
        return self.tool in HANDOFF_TOOLS

    def _path(self, path):
        return os.path.join(self.folder, os.path.expanduser(path))


def _texts(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, (dict, list)):
        for value in node.values() if isinstance(node, dict) else node:
            yield from _texts(value)


def refusal(event, guard, denial):
    """The reason to deny the call, or None when there is no denial or the developer's override lifts it."""
    if not denial:
        return None
    reason = f"{guard}: {denial.reason}"
    if not denial.rule or not override:
        return reason
    return None if override.lifted(event, guard, denial.rule) else reason + override.note(guard, denial.rule)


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
