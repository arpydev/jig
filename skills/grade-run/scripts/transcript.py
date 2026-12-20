#!/usr/bin/env python3
"""Render Claude Code transcripts (.jsonl) as plain text for the run grader.

Usage: python3 -I transcript.py <run.jsonl> [<run.jsonl> ...] [USER_LABEL] > transcript.txt

Pass several files, oldest first: the sessions of one developer-driven run (each starts with a
===== SESSION line), or the implementer runs of one ticket worked more than once (a rework, each
starts with a ===== RUN line). They are rendered into one transcript. USER_LABEL names who wrote the plain user
messages: DEVELOPER for a session the developer drove (the default), ORCHESTRATOR for an
implementer subagent, whose prompt came from the orchestrating session.

Keeps the developer's messages, Claude's text, every tool call with its input, and the head and
tail of each tool result (the command's opening and its pass/fail summary), so the grader can
check each claim against the tool output that backs it without reading every line of output.

Evidence is a user message with text, a tool result, Claude's text or a tool call. Every other
record type (hooks, snapshots, titles, API request echoes) and Claude's thinking is metadata, left
out. A user or assistant record in a layout this script doesn't read is unsupported: left out
with a warning on stderr when the file holds other evidence. If any file
is missing, unreadable or holds no evidence, the script names it on stderr, prints nothing on
stdout and exits 1, so grading stops before a grader starts or a ledger entry is added.
"""

import json
import sys

RESULT_HEAD = 200
RESULT_TAIL = 200
# Edit and Write bodies are the bulk of tool inputs; the grader reads those changes in the diff.
INPUT_CHARS = 300
FULL_INPUT_TOOLS = {"SubagentHandback"}
EVIDENCE_HINT = "evidence is a user message, Claude's text, a tool call or a tool result"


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


def trimmed(text):
    if len(text) <= RESULT_HEAD + RESULT_TAIL:
        return text
    cut = len(text) - RESULT_HEAD - RESULT_TAIL
    return f"{text[:RESULT_HEAD]}\n[... {cut} characters cut ...]\n{text[-RESULT_TAIL:]}"


def blocks_of_types(content, *types):
    return isinstance(content, list) and any(isinstance(b, dict) and b.get("type") in types for b in content)


def user_lines(content, user_label):
    if blocks_of_types(content, "tool_result"):
        return [f"[TOOL RESULT]\n{trimmed(text_of(content))}\n"]
    if (isinstance(content, str) or blocks_of_types(content, "text")) and text_of(content).strip():
        return [f"[{user_label}]\n{text_of(content)}\n"]
    return None


def assistant_lines(content):
    if not isinstance(content, list):
        return None
    lines = []
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text" and block.get("text", "").strip():
            lines.append(f"[CLAUDE]\n{block['text']}\n")
        elif block.get("type") == "tool_use":
            tool_input = json.dumps(block.get("input"), ensure_ascii=False)
            # A subagent's final report travels as this call; the grader checks it
            # against the transcript, so it is never cut short.
            limit = None if block.get("name") in FULL_INPUT_TOOLS else INPUT_CHARS
            lines.append(f"[TOOL CALL] {block.get('name')}\n{tool_input[:limit]}\n")
    if lines or blocks_of_types(content, "thinking", "redacted_thinking", "text"):
        return lines
    return None


def render(path, user_label):
    """Return (lines, problem): the rendered lines, or a diagnostic naming why the file holds no evidence."""
    lines, records, malformed, unsupported, metadata = [], 0, 0, 0, {}
    try:
        with open(path, encoding="utf-8") as handle:
            raw = handle.readlines()
    except (OSError, UnicodeDecodeError) as error:
        return [], f"cannot read ({error})"
    for line in raw:
        if not line.strip():
            continue
        records += 1
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            entry = None
        if not isinstance(entry, dict):
            malformed += 1
            continue
        kind = entry.get("type")
        message = entry.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if kind == "user":
            rendered = user_lines(content, user_label)
        elif kind == "assistant":
            rendered = assistant_lines(content)
        else:
            metadata[str(kind)] = metadata.get(str(kind), 0) + 1
            continue
        if rendered is None:
            unsupported += 1
        elif rendered:
            lines.extend(rendered)
        else:
            label = ("assistant thinking" if blocks_of_types(content, "thinking", "redacted_thinking")
                     else "assistant blank text")
            metadata[label] = metadata.get(label, 0) + 1
    if lines:
        if unsupported:
            print(f"transcript.py: {path}: warning: {unsupported} unsupported records left out", file=sys.stderr)
        return lines, None
    if not records:
        return [], f"empty file; {EVIDENCE_HINT}"
    kinds = ", ".join(sorted(metadata))
    counts = f"{malformed} malformed, {unsupported} unsupported, {sum(metadata.values())} metadata"
    return [], (f"no usable transcript evidence in {records} records ({counts}"
                f"{': ' + kinds if kinds else ''}); {EVIDENCE_HINT}")


def grader_reply(path):
    """(first user prompt, message of the last SubagentHandback call) of a subagent transcript.

    Either is None when the file has none. An unreadable file raises OSError."""
    prompt, reply = None, None
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(entry, dict):
                continue
            message = entry.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            if entry.get("type") == "user" and prompt is None and text_of(content).strip():
                prompt = text_of(content)
            elif entry.get("type") == "assistant" and isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_use" \
                            and block.get("name") == "SubagentHandback":
                        value = (block.get("input") or {}).get("message")
                        if isinstance(value, str):
                            reply = value
    return prompt, reply


def main(args):
    user_label = "DEVELOPER"
    if args and not args[-1].endswith(".jsonl"):
        user_label = args[-1]
        args = args[:-1]
    if not args:
        sys.exit("Usage: transcript.py <run.jsonl> [<run.jsonl> ...] [USER_LABEL]")
    output, problems = [], []
    for index, path in enumerate(args, start=1):
        if len(args) > 1:
            # A developer's run spans sessions; an implementer's ticket spans runs (reworks).
            unit = "SESSION" if user_label == "DEVELOPER" else "RUN"
            output.append(f"===== {unit} {index} of {len(args)}: {path} =====\n")
        lines, problem = render(path, user_label)
        if problem:
            problems.append(f"transcript.py: {path}: {problem}")
        output.extend(lines)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        print("Stop: do not grade until every requested session renders.", file=sys.stderr)
        sys.exit(1)
    for line in output:
        print(line)


if __name__ == "__main__":
    main(sys.argv[1:])
