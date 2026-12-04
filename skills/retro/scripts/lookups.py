#!/usr/bin/env python3
"""List the exploration a run did, so the retro can count repeated lookups and turn them into scripts.

Usage:
  python3 -I lookups.py <session.jsonl> [<session.jsonl> ...]                # one run, oldest first
  python3 -I lookups.py --scripts-only <session.jsonl> [<session.jsonl> ...]  # script runs only
  python3 -I lookups.py --record <runData> <run> [--baseline] <session.jsonl> [...]
  python3 -I lookups.py --checked <runData>

Prints the run's totals, how many times each workflow script ran, then one line per exploration
call: its number, tool, result size and a one-line summary of its input. A "---" line marks
each developer message, so the calls can be grouped by the question they were answering.
Result contents are never printed, only their sizes.

An exploration call is a Grep, Glob, Read, WebFetch, WebSearch or Agent call, a read-type MCP
call (get, search, list, read, fetch, lookup, query or view in its name), or a Bash command
whose first program reads rather than changes (grep, find, cat, git log, gh pr view and the
like). A Bash command that runs a workflow script counts as a script run, not as exploration.
Reads of a skill's own files (under ~/.claude/skills, the core or an installed pack) are the
skill working as designed, so they're counted on the totals line but not listed.
Workflow scripts are the files in <skills>/*/scripts/ of the core (next to this file), the
installed skills and every pack in <claude home>/workflow-packs.
Subagents' own tool calls live in separate transcripts and aren't counted here; the Agent call
that started them is, with the size of its report.

The run cost line gives the run's tokens (input, cache and output, once per message, with the
subagents' transcripts in <session-id>/subagents/ next to each session), its
wall-clock minutes (between the entries of each session, leaving out idle gaps over 30 minutes) and its code index queries
(calls to code_index.py).

--record appends the run's row to <runData>/code-index.md, the code index trial's table, unless
the run already has one (--baseline marks a run from before the code index), then prints
"code index check due" once 10 runs have used the index since the last check or a month has
passed, and "code index trial ended: decide keep, expand or remove" once the trial is over.
--checked sets the table's last check to today and the number of rows it had, after the developer
has seen the table; the 10 runs are counted from the rows added after it.
"""

import json
import os
import re
import shlex
import sys
from calendar import monthrange
from collections import Counter
from datetime import date, datetime, timezone
from glob import glob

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
SEGMENT_SPLIT = re.compile(r"&&|\|\||;|\|")
# why: the code index trial's dates; remove after the trial decision
FIRST_CHECK_DUE = date(2027, 1, 4)
TRIAL_ENDS = date(2027, 6, 4)
CHECK_EVERY_RUNS = 10
IDLE_SECONDS = 30 * 60
TABLE = "code-index.md"
USAGE_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")


def skill_roots():
    home = os.environ.get("CLAUDE_HOME") or os.path.expanduser("~/.claude")
    roots = [os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), os.path.join(home, "skills")]
    packs = os.path.join(home, "workflow-packs")
    if os.path.exists(packs):
        with open(packs) as fh:
            roots += [os.path.join(line.strip(), "skills") for line in fh if line.strip()]
    return roots


def skills_root():
    return skill_roots()[0]


def workflow_scripts(roots):
    if isinstance(roots, str):
        roots = [roots]
    names = set()
    for root in roots:
        names |= _scripts_in(root)
    return names


def _scripts_in(root):
    names = set()
    for skill in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        folder = os.path.join(root, skill, "scripts")
        if not os.path.isdir(folder):
            continue
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            if os.path.isfile(path) and not name.startswith(("test_", ".")):
                names.add(name)
    return names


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


def scripts_in(command, scripts):
    found = []
    for segment in SEGMENT_SPLIT.split(command):
        name = program_of(tokens(segment.strip()))
        if name in scripts:
            found.append(name)
    return found


def is_read_segment(words):
    while words and "=" in words[0] and not words[0].startswith("-"):
        words = words[1:]  # leading VAR=value
    if not words:
        return None
    program = os.path.basename(words[0])
    if program == "cd":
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


def short_name(name):
    """mcp__plugin_atlassian_atlassian__getJiraIssue -> mcp:getJiraIssue"""
    return f"mcp:{name.rsplit('__', 1)[-1]}"[:24] if name.startswith("mcp__") else name[:24]


def size(chars):
    return f"{chars / 1000:.1f}k" if chars >= 1000 else str(chars)


def scan(paths, spend=None):
    events, calls, results = [], {}, {}
    spend = {"usage": {}, "spans": [], "last": None} if spend is None else spend
    for path in paths:
        times = []
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if entry.get("timestamp"):
                    at = datetime.fromisoformat(entry["timestamp"].replace("Z", "+00:00"))
                    times.append(at if at.tzinfo else at.replace(tzinfo=timezone.utc))
                add_usage(entry, spend["usage"])
                content = (entry.get("message") or {}).get("content")
                if entry.get("type") == "user":
                    blocks = content if isinstance(content, list) else []
                    tool_results = [b for b in blocks if isinstance(b, dict) and b.get("type") == "tool_result"]
                    for block in tool_results:
                        results[block.get("tool_use_id")] = len(text_of(block.get("content")))
                    if not tool_results and not entry.get("isMeta"):
                        events.append(("developer", one_line(text_of(content), DEVELOPER_CHARS)))
                elif entry.get("type") == "assistant" and isinstance(content, list):
                    for block in content:
                        if isinstance(block, dict) and block.get("type") == "tool_use":
                            calls[block.get("id")] = (block.get("name", ""), block.get("input"))
                            events.append(("call", block.get("id")))
        times.sort()
        if times:
            spend["last"] = max(spend["last"] or times[-1], times[-1])
        spend["spans"] += [(a, b) for a, b in zip(times, times[1:]) if (b - a).total_seconds() <= IDLE_SECONDS]
        for subagent in sorted(glob(os.path.join(os.path.splitext(path)[0], "subagents", "*.jsonl"))):
            with open(subagent, encoding="utf-8") as handle:
                for line in handle:
                    try:
                        add_usage(json.loads(line), spend["usage"])
                    except json.JSONDecodeError:
                        continue
    return events, calls, results


def add_usage(entry, usage_by_message):
    usage = (entry.get("message") or {}).get("usage")
    if isinstance(usage, dict):
        key = entry["message"].get("id") or len(usage_by_message)
        usage_by_message[key] = sum(usage.get(k) or 0 for k in USAGE_KEYS)


def explore(paths, scripts=None):
    scripts = workflow_scripts(skill_roots()) if scripts is None else scripts
    own_files = SKILL_PATHS + tuple(os.path.realpath(r) + "/" for r in skill_roots())
    spend = {"usage": {}, "spans": [], "last": None}
    events, calls, results = scan(paths, spend)
    script_runs = Counter()
    lines, explored, explored_chars, number, skill_reads, index_queries = [], 0, 0, 0, 0, 0
    pending_developer = None
    for kind, value in events:
        if kind == "developer":
            pending_developer = value
            continue
        name, tool_input = calls[value]
        if name == "Bash":
            command = (tool_input or {}).get("command", "")
            index_queries += scripts_in(command, {"code_index.py"}).count("code_index.py")
            ran = scripts_in(command, scripts)
            if ran:
                script_runs.update(ran)
                continue
        if not is_exploration(name, tool_input):
            continue
        summary = summarise(name, tool_input)
        if any(marker in summary for marker in own_files):
            skill_reads += 1
            continue
        number += 1
        explored += 1
        chars = results.get(value, 0)
        explored_chars += chars
        if pending_developer is not None:
            lines.append(f"--- developer: {pending_developer}")
            pending_developer = None
        lines.append(f"{number:>4}  {short_name(name):<24} {size(chars):>6}  {one_line(summary, INPUT_CHARS)}")
    spans = spend["spans"]
    cost = {
        "code index queries": index_queries,
        "exploration calls": explored,
        "characters returned": explored_chars,
        "tokens": sum(spend["usage"].values()),
        "minutes": round(sum((end - start).total_seconds() for start, end in spans) / 60),
        "date": (spend["last"] or datetime.now()).date().isoformat(),
    }
    return {"lines": lines, "skill reads": skill_reads, "script runs": script_runs, "cost": cost}


def report(paths, scripts_only=False, scripts=None):
    found = explore(paths, scripts)
    cost = found["cost"]
    out = []
    if not scripts_only:
        out.append(f"Exploration calls: {cost['exploration calls']} (results {size(cost['characters returned'])} chars)"
                   f" across {len(paths)} session(s); {found['skill reads']} skill-file reads left out")
        out.append(f"Run cost: {cost['tokens']} tokens, {cost['minutes']} minutes,"
                   f" {cost['code index queries']} code index queries")
    runs = ", ".join(f"{name} x{count}" for name, count in sorted(found["script runs"].items())) or "none"
    out.append(f"Script runs: {runs}")
    if not scripts_only and found["lines"]:
        out.append("")
        out.append(f"{'#':>4}  {'tool':<24} {'result':>6}  input")
        out.extend(found["lines"])
    return "\n".join(out)


COLUMNS = ("code index queries", "exploration calls", "characters returned", "tokens", "minutes")
TABLE_HEAD = ("# Code index trial\n\nLast check: none\n\n"
              "| Run | Date | Code index queries | Exploration calls | Characters returned | Tokens | Minutes |\n"
              "|---|---|---|---|---|---|---|\n")


def table_rows(text):
    rows = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == len(COLUMNS) + 2 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", cells[1]):
            rows.append({"run": cells[0], "date": date.fromisoformat(cells[1]), "queries": int(cells[2] or 0)})
    return rows


def last_check(text):
    """The last check's date and the number of rows the table had then (None from an older table)."""
    match = re.search(r"^Last check: (\d{4}-\d{2}-\d{2})(?: after (\d+) rows)?", text, re.MULTILINE)
    if not match:
        return None, None
    return date.fromisoformat(match.group(1)), int(match.group(2)) if match.group(2) else None


def month_after(day):
    year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def trial_status(text, today):
    if today >= TRIAL_ENDS:
        return "code index trial ended: decide keep, expand or remove"
    checked, rows_then = last_check(text)
    rows = table_rows(text)
    if rows_then is not None:
        rows = rows[rows_then:]
    elif checked is not None:
        rows = [r for r in rows if r["date"] > checked]
    since = [r for r in rows if r["queries"] > 0]
    due_by = FIRST_CHECK_DUE if checked is None else month_after(checked)
    return "code index check due" if len(since) >= CHECK_EVERY_RUNS or today >= due_by else ""


def read_table(run_data):
    path = os.path.join(run_data, TABLE)
    if not os.path.isfile(path):
        return path, TABLE_HEAD
    with open(path, encoding="utf-8") as handle:
        return path, handle.read()


def record(run_data, run, paths, baseline=False, scripts=None, today=None):
    run = run.strip()
    if "|" in run:
        sys.exit(f"A run name can't contain '|': {run}")
    name = f"{run} (baseline)" if baseline else run
    path, text = read_table(run_data)
    if any(r["run"] == name for r in table_rows(text)):
        message = f"{name}: already recorded in {path}"
    else:
        cost = explore(paths, scripts)["cost"]
        row = f"| {name} | {cost['date']} | " + " | ".join(str(cost[c]) for c in COLUMNS) + " |\n"
        text = text if text.endswith("\n") else text + "\n"
        text += row
        os.makedirs(run_data, exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        message = f"recorded in {path}: {row.strip()}"
    status = trial_status(text, today or date.today())
    return message + (f"\n{status}: see {path}" if status else "")


def checked(run_data, today=None):
    path, text = read_table(run_data)
    day = f"{(today or date.today()).isoformat()} after {len(table_rows(text))} rows"
    if re.search(r"^Last check: ", text, re.MULTILINE):
        text = re.sub(r"^Last check: .*$", f"Last check: {day}", text, count=1, flags=re.MULTILINE)
    else:
        text = f"Last check: {day}\n\n" + text
    os.makedirs(run_data, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return f"last check set to {day} in {path}"


def main(argv):
    if argv[:1] == ["--checked"] and len(argv) == 2:
        print(checked(argv[1]))
        return
    if argv[:1] == ["--record"]:
        baseline = "--baseline" in argv
        rest = [a for a in argv[1:] if a != "--baseline"]
        if len(rest) < 3:
            sys.exit("Usage: lookups.py --record <runData> <run> [--baseline] <session.jsonl> [...]")
        missing = [p for p in rest[2:] if not os.path.isfile(p)]
        if missing:
            sys.exit(f"No such transcript: {', '.join(missing)}")
        print(record(rest[0], rest[1], rest[2:], baseline))
        return
    scripts_only = "--scripts-only" in argv
    paths = [a for a in argv if a != "--scripts-only"]
    if not paths:
        sys.exit("Usage: lookups.py [--scripts-only] <session.jsonl> [<session.jsonl> ...]")
    missing = [p for p in paths if not os.path.isfile(p)]
    if missing:
        sys.exit(f"No such transcript: {', '.join(missing)}")
    print(report(paths, scripts_only))


if __name__ == "__main__":
    main(sys.argv[1:])
