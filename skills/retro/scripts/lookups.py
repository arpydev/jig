#!/usr/bin/env python3
"""List the exploration and actions a run did, so the retro can count repeated ones and turn them into scripts.

Usage:
  python3 -I lookups.py <session id or .jsonl> [...]                # one run, oldest first
  python3 -I lookups.py --scripts-only <session id or .jsonl> [...]  # script runs only
  python3 -I lookups.py --record <runData> <run> [--baseline] <session id or .jsonl> [...]
  python3 -I lookups.py --checked <runData>

Prints the run's totals, how many times each workflow script ran, then an Exploration list and
an Actions list, one line per call: its number, tool, result size and a one-line summary of its
input. A "---" line marks each developer message, so the calls can be grouped by the question
they answered or the outcome they reached. Result contents are never printed, only their sizes.

An action call is any other call except a file edit (Edit, Write), a workflow script, the
harness's own tools (task list, skill loading, questions) and the desktop app's tools: a
deploy, a push, a tracker write, a build or a test run. Shell keywords and echo don't decide
whether a Bash command reads, so a `for ...; do cat ...; done` loop is exploration.

An exploration call is a Grep, Glob, Read, WebFetch, WebSearch or Agent call, a read-type MCP
call (get, search, list, read, fetch, lookup, query or view in its name), or a Bash command
whose first program reads rather than changes (grep, find, cat, git log, gh pr view and the
like). A Bash command that runs a workflow script counts as a script run, not as exploration.
Reads of a skill's own files (under ~/.claude/skills, the core or an installed pack) are the
skill working as designed, so they're counted on the totals line but not listed.
Workflow scripts are the files in <skills>/*/scripts/ of the core (next to this file), the
installed skills and every pack in <claude home>/workflow-packs, and in the scripts/ folder
beside each of those skills/ folders (a pack's own scripts).
Subagents' own tool calls live in separate transcripts and aren't counted here; the Agent call
that started them is, with the size of its report.

The run cost line gives the run's tokens (input, cache and output, once per message, with the
subagents' transcripts in <session-id>/subagents/ next to each session), its
wall-clock minutes (between the entries of each session, leaving out idle gaps over 30 minutes) and its code index queries
(calls to code_index.py).

A Codex session (a rollout, read through rollout.py) is left out of the lookup counts, since every Codex call is an
`exec`; the report says "Lookups: not available for Codex (<thread id>)", and --record leaves them out (a run that is Codex only gets no row).

--record adds the run's row to the code index trial's table and --checked marks the table checked;
see trial.py.
"""

import json
import os
import re
import shlex
import sys
from collections import Counter
from datetime import datetime, timezone
from glob import escape, glob

INPUT_CHARS = 160
DEVELOPER_CHARS = 80
SEARCH_TOOLS = {"Grep", "Glob", "Read", "WebFetch", "WebSearch", "Agent"}
READ_MCP = re.compile(r"(get|search|list|read|fetch|lookup|query|view)", re.IGNORECASE)
READ_PROGRAMS = {
    "grep", "rg", "find", "ls", "cat", "head", "tail", "less", "wc", "tree", "jq", "file", "stat",
    "diff", "awk", "realpath", "readlink", "which", "du",
}
READ_SUBCOMMANDS = {
    "git": {"log", "show", "diff", "grep", "blame", "ls-files", "ls-tree", "branch", "status",
            "rev-parse", "describe", "tag", "remote", "cat-file", "for-each-ref", "shortlog"},
    "gh": {"pr", "issue", "api", "search", "run", "repo", "release", "workflow"},
}
WRITE_WHEN_REDIRECTED = {"cat", "tee"}
SKILL_PATHS = ("/.claude/skills/",)  # a skill reading its own files isn't a lookup; skill_roots() adds the rest
GH_WRITE = {"create", "merge", "close", "edit", "comment", "review", "reopen", "delete", "rerun"}
SEGMENT_SPLIT = re.compile(r"&&|\|\||;|\||\n")
IDLE_SECONDS = 30 * 60
USAGE_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "..", "hooks")]
import resolve  # noqa: E402
import rollout  # noqa: E402
import trial  # noqa: E402


def skill_roots():
    roots = [os.path.dirname(os.path.dirname(HERE)), os.path.join(resolve.claude_home(), "skills")]
    packs = os.path.join(resolve.claude_home(), "workflow-packs")
    if os.path.exists(packs):
        with open(packs) as fh:
            roots += [os.path.join(line.strip(), "skills") for line in fh if line.strip()]
    return roots


def skills_root():
    return skill_roots()[0]


def workflow_scripts(roots):
    """{script name: the subcommands its source defines}, and the `jig` program's commands."""
    found = {"jig": frozenset("status next runs grill spec tickets implement implement-spec review retro resume gate "
                              "launch init doctor check claim report checks merge ended triage advance free events brief guard ui".split())}
    for root in [roots] if isinstance(roots, str) else roots:
        for name, subcommands in _scripts_in(root).items():
            found[name] = found.get(name, frozenset()) | subcommands
    return found


ADD_PARSER = re.compile(r"""add_parser\(\s*["']([\w-]+)["']""")
ADD_PARSER_LOOP = re.compile(r"""for\s+(\w+)\s+in\s+[(\[]([^)\]]*)[)\]]\s*:\s*\n\s*(?:\w+\s*=\s*)?\w+\.add_parser\(\1\b""")
QUOTED = re.compile(r"""["']([\w-]+)["']""")


def subcommands_of(source):
    """The subcommands a script's source adds with add_parser, by name or in a loop over names."""
    looped = [name for _, names in ADD_PARSER_LOOP.findall(source) for name in QUOTED.findall(names)]
    return frozenset(ADD_PARSER.findall(source) + looped)


def _scripts_in(root):
    folders = [os.path.join(root, skill, "scripts") for skill in (sorted(os.listdir(root)) if os.path.isdir(root) else [])]
    if os.path.basename(os.path.normpath(root)) == "skills":
        folders.append(os.path.join(os.path.dirname(os.path.normpath(root)), "scripts"))
    found = {}
    for folder in folders:
        if not os.path.isdir(folder):
            continue
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            if os.path.isfile(path) and not name.startswith(("test_", ".")):
                with open(path, encoding="utf-8", errors="replace") as source:
                    found[name] = subcommands_of(source.read())
    return found


def text_of(content):
    if isinstance(content, str):
        return content
    parts = []
    for block in content or []:
        if isinstance(block, dict):
            if block.get("type") == "text":
                parts.append(block.get("text", ""))
            elif block.get("type") == "tool_result":
                parts.append(text_of(block.get("content")))
    return "\n".join(parts)


def one_line(text, limit):
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def tokens(segment):
    try:
        return shlex.split(segment)
    except ValueError:
        return segment.split()


RUNNERS = {"python", "python3", "bash", "sh", "zsh", "env", "uv", "uvx"}


def program_of(words):
    """The program a command segment runs: skips VAR=value, and interpreters and their flags."""
    words = list(words)
    while words and "=" in words[0] and not words[0].startswith("-"):
        words.pop(0)
    while words and (os.path.basename(words[0]) in RUNNERS or words[0].startswith("-")):
        words.pop(0)
    return os.path.basename(words[0]) if words else None


HEREDOC = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"]?)([\w.-]+)\1")


def without_heredocs(command):
    """The command with each heredoc's body left out, since a body is text, not a command."""
    kept, ends = [], []
    for line in command.split("\n"):
        if ends:
            if line.strip() == ends[0]:
                ends.pop(0)
            continue
        kept.append(line)
        ends = [m.group(2) for m in HEREDOC.finditer(line)]
    return "\n".join(kept)


ASSIGNMENT = re.compile(r"^([A-Za-z_]\w*)=(.*)$")
VARIABLE = re.compile(r"\$\{?([A-Za-z_]\w*)\}?")


def segments(command):
    """Each command segment's words, heredoc bodies left out, with `$NAME` filled in from a plain `NAME=value`
    segment earlier in the command, so `D=.../drive.py; python3 $D done` is seen as running drive.py."""
    names = {}
    for segment in SEGMENT_SPLIT.split(without_heredocs(command)):
        words = tokens(segment.strip())
        pairs = [ASSIGNMENT.match(w) for w in words]
        if words and all(pairs):
            names.update(m.groups() for m in pairs)
            continue
        yield [VARIABLE.sub(lambda m: names.get(m.group(1), m.group(0)), w) for w in words]


def scripts_in(command, scripts):
    """[(script, subcommand)] for each workflow script the command runs. scripts is a set of names or
    workflow_scripts()'s map; the subcommand is the first word after the script that the script defines, so an
    argument such as a token, a path or a name never becomes a label, and None when there is none."""
    known = scripts if isinstance(scripts, dict) else dict.fromkeys(scripts, frozenset())
    found = []
    for words in segments(command):
        name = program_of(words)
        if name in known:
            rest = words[[os.path.basename(w) for w in words].index(name) + 1:]
            found.append((name, next((w for w in rest if w in known[name]), None)))
    return found


SHELL_KEYWORDS = {"do", "then", "else", "elif", "{", "(", "!"}
NEUTRAL = {"cd", "for", "while", "if", "done", "fi", "}", ")", "echo", "printf", "true", "export"}


def is_read_segment(words):
    while words and (words[0] in SHELL_KEYWORDS or ("=" in words[0] and not words[0].startswith("-"))):
        words = words[1:]  # leading VAR=value
    if not words:
        return None
    program = os.path.basename(words[0])
    if program in NEUTRAL:
        return None
    if program in WRITE_WHEN_REDIRECTED and any(w.startswith(">") for w in words):
        return False  # cat > file <<EOF writes a file
    if program in READ_PROGRAMS:
        return True
    if program == "sed":
        return "-n" in words
    if program == "aws":
        return len(words) > 2 and words[2].startswith(("describe", "get", "list"))
    if program == "gh":
        if len(words) < 2 or words[1] not in READ_SUBCOMMANDS["gh"]:
            return False
        return not (set(words[2:3]) & GH_WRITE) and "-X" not in words and "--method" not in words
    if program == "git":
        rest = words[1:]
        while rest and rest[0].startswith("-"):
            rest = rest[2:] if rest[0] in ("-C", "-c") else rest[1:]
        return bool(rest) and rest[0] in READ_SUBCOMMANDS["git"]
    return False


def is_read_bash(command):
    for segment in SEGMENT_SPLIT.split(command):
        verdict = is_read_segment(tokens(segment.strip()))
        if verdict is not None:
            return verdict  # the first real program decides
    return False


def summarise(name, tool_input):
    tool_input = tool_input or {}
    if name == "Bash":
        return tool_input.get("command", "")
    if name == "Read":
        extra = f" @{tool_input['offset']}" if tool_input.get("offset") else ""
        return f"{tool_input.get('file_path', '')}{extra}"
    if name == "Grep":
        where = tool_input.get("path") or tool_input.get("glob") or ""
        return f"{tool_input.get('pattern', '')!r} {where}".strip()
    if name == "Glob":
        return f"{tool_input.get('pattern', '')} {tool_input.get('path', '')}".strip()
    if name == "Agent":
        return f"[{tool_input.get('subagent_type', 'general-purpose')}] {tool_input.get('description', '')}"
    if name in ("WebFetch", "WebSearch"):
        return tool_input.get("url") or tool_input.get("query", "")
    return json.dumps(tool_input, ensure_ascii=False)


def is_exploration(name, tool_input):
    if name in SEARCH_TOOLS:
        return True
    if name == "Bash":
        return is_read_bash((tool_input or {}).get("command", ""))
    if name.startswith("mcp__"):
        return bool(READ_MCP.search(name.rsplit("__", 1)[-1]))
    return False


NOT_ACTIONS = {
    "Edit", "Write", "MultiEdit", "NotebookEdit",
    "TodoWrite", "Skill", "ToolSearch", "AskUserQuestion", "EnterPlanMode", "ExitPlanMode", "Monitor", "TaskOutput",
}
APP_TOOLS = "mcp__ccd_"


def is_action(name):
    return name not in NOT_ACTIONS and not name.startswith(APP_TOOLS)


class Listing:
    def __init__(self):
        self.lines, self.count, self.chars, self.pending = [], 0, 0, None

    def add(self, name, chars, summary):
        self.count += 1
        self.chars += chars
        if self.pending is not None:
            self.lines.append(f"--- developer: {self.pending}")
            self.pending = None
        self.lines.append(f"{self.count:>4}  {short_name(name):<24} {size(chars):>6}  {one_line(summary, INPUT_CHARS)}")


def short_name(name):
    """mcp__plugin_atlassian_atlassian__getJiraIssue -> mcp:getJiraIssue"""
    return f"mcp:{name.rsplit('__', 1)[-1]}"[:24] if name.startswith("mcp__") else name[:24]


def size(chars):
    return f"{chars / 1000:.1f}k" if chars >= 1000 else str(chars)


NOTIFIED_TAGS = re.compile(r"<(?:tool-use-id|task-id)>([^<]+)</")
TASK_ID = re.compile(r"\b(?:ID|agentId):\s*([\w-]+)")


def is_task_notification(text):
    return text.lstrip().startswith("<task-notification>")


def note_notification(text, at, notified):
    for key in NOTIFIED_TAGS.findall(text):
        notified[key.strip()] = at


def at_of(entry):
    if not entry.get("timestamp"):
        return None
    at = datetime.fromisoformat(entry["timestamp"].replace("Z", "+00:00"))
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def scan(paths):
    """Read transcripts in order. events is [(kind, value, time)]: ("developer", text) for a user message,
    ("call", id) for a tool call, ("result", id) for its result, ("reply", message id) for an assistant line
    with no call and ("notice", None) for a task notification queued as an attachment. spend also keeps each
    result's time ("ends"), each task notification's time by tool-use and task id ("notified"), the task id a
    background launch printed ("task ids") and the ids of the messages that called a tool ("tool messages"),
    since one message can be written over several lines.
    """
    events, calls, results = [], {}, {}
    spend = {"usage": {}, "spans": [], "last": None, "ends": {}, "notified": {}, "task ids": {}, "tool messages": set()}
    for path in paths:
        times = []
        for entry in rollout.records(path):
            at = at_of(entry)
            if at:
                times.append(at)
            add_usage(entry, spend["usage"])
            content = (entry.get("message") or {}).get("content")
            if entry.get("type") == "user":
                blocks = content if isinstance(content, list) else []
                tool_results = [b for b in blocks if isinstance(b, dict) and b.get("type") == "tool_result"]
                for block in tool_results:
                    text = text_of(block.get("content"))
                    results[block.get("tool_use_id")] = len(text)
                    spend["ends"][block.get("tool_use_id")] = at
                    task = TASK_ID.search(text)
                    if task:
                        spend["task ids"][block.get("tool_use_id")] = task.group(1)
                    events.append(("result", block.get("tool_use_id"), at))
                if not tool_results:
                    text = text_of(content)
                    if is_task_notification(text):
                        note_notification(text, at, spend["notified"])
                    if not entry.get("isMeta"):
                        events.append(("developer", one_line(text, DEVELOPER_CHARS), at))
            elif entry.get("type") == "attachment":
                prompt = (entry.get("attachment") or {}).get("prompt")
                if isinstance(prompt, str) and is_task_notification(prompt):
                    note_notification(prompt, at, spend["notified"])
                    events.append(("notice", None, at))
            elif entry.get("type") == "assistant" and isinstance(content, list):
                used_tool = False
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        calls[block.get("id")] = (block.get("name", ""), block.get("input"))
                        events.append(("call", block.get("id"), at))
                        used_tool = True
                message_id = entry["message"].get("id")
                if used_tool and message_id:
                    spend["tool messages"].add(message_id)
                if not used_tool:
                    events.append(("reply", message_id, at))
        times.sort()
        if times:
            spend["last"] = max(spend["last"] or times[-1], times[-1])
        spend["spans"] += [(a, b) for a, b in zip(times, times[1:]) if (b - a).total_seconds() <= IDLE_SECONDS]
        for subagent in rollout.subagents_of(path):
            for entry in rollout.records(subagent):
                add_usage(entry, spend["usage"])
    return events, calls, results, spend


def add_usage(entry, usage_by_message):
    usage = (entry.get("message") or {}).get("usage")
    if isinstance(usage, dict):
        key = entry["message"].get("id") or len(usage_by_message)
        usage_by_message[key] = sum(usage.get(k) or 0 for k in USAGE_KEYS)


def explore(paths, scripts=None):
    scripts = workflow_scripts(skill_roots()) if scripts is None else scripts
    own_files = SKILL_PATHS + tuple(os.path.realpath(r) + "/" for r in skill_roots())
    events, calls, results, spend = scan(paths)
    script_runs = Counter()
    explored, acted = Listing(), Listing()
    skill_reads, index_queries = 0, 0
    for kind, value, _ in events:
        if kind == "developer":
            explored.pending = acted.pending = value
            continue
        if kind != "call":
            continue
        name, tool_input = calls[value]
        if name == "Bash":
            command = (tool_input or {}).get("command", "")
            index_queries += len(scripts_in(command, {"code_index.py"}))
            ran = [name for name, _ in scripts_in(command, scripts)]
            if ran:
                script_runs.update(ran)
                continue
        summary = summarise(name, tool_input)
        if is_exploration(name, tool_input):
            if any(marker in summary for marker in own_files):
                skill_reads += 1
            else:
                explored.add(name, results.get(value, 0), summary)
        elif is_action(name):
            acted.add(name, results.get(value, 0), summary)
    spans = spend["spans"]
    cost = {
        "code index queries": index_queries,
        "exploration calls": explored.count,
        "characters returned": explored.chars,
        "tokens": sum(spend["usage"].values()),
        "minutes": round(sum((end - start).total_seconds() for start, end in spans) / 60),
        "date": (spend["last"] or datetime.now()).date().isoformat(),
    }
    return {"lines": explored.lines, "actions": acted, "skill reads": skill_reads, "script runs": script_runs,
            "cost": cost}


def report(paths, scripts_only=False, scripts=None):
    found = explore(paths, scripts)
    cost = found["cost"]
    actions = found["actions"]
    out = []
    if not scripts_only:
        out.append(f"Exploration calls: {cost['exploration calls']} (results {size(cost['characters returned'])} chars)"
                   f" across {len(paths)} session(s); {found['skill reads']} skill-file reads left out")
        out.append(f"Action calls: {actions.count} (results {size(actions.chars)} chars)")
        out.append(f"Run cost: {cost['tokens']} tokens, {cost['minutes']} minutes,"
                   f" {cost['code index queries']} code index queries")
    runs = ", ".join(f"{name} x{count}" for name, count in sorted(found["script runs"].items())) or "none"
    out.append(f"Script runs: {runs}")
    if not scripts_only:
        for title, lines in (("Exploration", found["lines"]), ("Actions", actions.lines)):
            if lines:
                out += ["", title, f"{'#':>4}  {'tool':<24} {'result':>6}  input", *lines]
    return "\n".join(out)


def resolve_transcripts(args):
    """Each argument as a transcript path: an existing file as is, a bare session id as the one
    `<projects>/*/<id>.jsonl` (projects is $CLAUDE_PROJECTS_DIR or <claude home>/projects) or a Codex thread id as the one
    `$CODEX_HOME/sessions/*/*/*/rollout-*-<id>.jsonl` (CODEX_HOME defaults to ~/.codex). Exits on no match or several."""
    projects = os.environ.get("CLAUDE_PROJECTS_DIR") or os.path.join(resolve.claude_home(), "projects")
    codex = os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex")
    resolved, missing = [], []
    for arg in args:
        if os.path.isfile(arg):
            resolved.append(arg)
        elif "/" in arg or os.sep in arg or arg.endswith(".jsonl"):
            missing.append(arg)
        else:
            found = sorted(glob(os.path.join(escape(projects), "*", escape(arg) + ".jsonl")))
            found += sorted(glob(os.path.join(escape(codex), "sessions", "*", "*", "*", f"rollout-*-{escape(arg)}.jsonl")))
            if len(found) > 1:
                sys.exit(f"Session id {arg} matches {len(found)} transcripts: {', '.join(found)}")
            if found:
                resolved.append(found[0])
            else:
                missing.append(arg)
    if missing:
        sys.exit(f"No such transcript: {', '.join(missing)}")
    return resolved


def split_codex(paths):
    """(Claude transcripts, Codex rollouts): every Codex call is an `exec`, so its lookups can't be told apart."""
    return [p for p in paths if not rollout.is_rollout(p)], [p for p in paths if rollout.is_rollout(p)]


def not_available(codex):
    return "Lookups: not available for Codex (" + ", ".join(rollout.thread_id(p) for p in codex) + ")"


def main(argv):
    if argv[:1] == ["--checked"] and len(argv) == 2:
        print(trial.checked(os.path.expanduser(argv[1])))
        return
    if argv[:1] == ["--record"]:
        baseline = "--baseline" in argv
        rest = [a for a in argv[1:] if a != "--baseline"]
        if len(rest) < 3:
            sys.exit("Usage: lookups.py --record <runData> <run> [--baseline] <session id or .jsonl> [...]")
        paths, codex = split_codex(resolve_transcripts(rest[2:]))
        if codex and not paths:
            print("Code index trial: nothing recorded, the run is Codex only")
        else:
            print(trial.record(os.path.expanduser(rest[0]), rest[1], lambda: explore(paths)["cost"], baseline))
        return
    scripts_only = "--scripts-only" in argv
    paths = [a for a in argv if a != "--scripts-only"]
    if not paths:
        sys.exit("Usage: lookups.py [--scripts-only] <session id or .jsonl> [...]")
    paths, codex = split_codex(resolve_transcripts(paths))
    if paths or not codex:
        print(report(paths, scripts_only))
    if codex:
        print(not_available(codex))


if __name__ == "__main__":
    main(sys.argv[1:])
