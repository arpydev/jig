#!/usr/bin/env python3
"""Read a Codex rollout (~/.codex/sessions/YYYY/MM/DD/rollout-<time>-<thread id>.jsonl) as Claude-shaped records.

Used by timing.py, cost.py and lookups.py through records(), so they read a Codex session the way they read a
Claude one. A rollout's records map as follows:
- event_msg item_completed UserMessage (or event_msg user_message) -> a user record with the text.
- response_item message from the assistant -> an assistant text record.
- response_item custom_tool_call (`exec`) -> a Bash tool_use whose command is the script's string literals;
  function_call -> a tool_use under its own name with its parsed arguments.
- response_item custom_tool_call_output, function_call_output -> a user tool_result with the same call id.
- token_usage_record -> the usage of the assistant records since the previous one, all given its response_id as
  message id: cache read = cached_input_tokens, cache creation = cache_write_input_tokens (both part of
  input_tokens), input_tokens = the rest of the input, output = output_tokens.
Everything else (session_meta, developer and AGENTS messages, reasoning, world_state, token_count) is metadata.

A subagent's rollout names its parent in session_meta.parent_thread_id; subagents() finds them beside the rollout.
"""

import json
import os
import re
from glob import escape, glob

FILE_NAME = re.compile(r"^rollout-\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d-(.+)\.jsonl$")
STRING_LITERAL = re.compile(r"""(["'`])((?:(?!\1)[^\\]|\\.)*)\1""", re.DOTALL)


def json_lines(path):
    """The dict records of a .jsonl file, skipping lines that don't parse."""
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            yield entry


def first_record(path):
    try:
        with open(path, encoding="utf-8") as f:
            entry = json.loads(f.readline())
    except (OSError, ValueError):
        return None
    return entry if isinstance(entry, dict) else None


def is_rollout(path):
    first = first_record(path)
    return bool(first) and first.get("type") == "session_meta" and os.path.basename(path).startswith("rollout-")


def meta_of(path):
    first = first_record(path)
    payload = first.get("payload") if first and first.get("type") == "session_meta" else None
    return payload if isinstance(payload, dict) else {}


def thread_id(path):
    named = FILE_NAME.match(os.path.basename(path))
    return meta_of(path).get("id") or (named.group(1) if named else os.path.basename(path))


def text_parts(content):
    """The text of a list of {"type": "...text", "text": ...} parts, or of a plain string."""
    if isinstance(content, str):
        return content
    return "\n".join(p["text"] for p in content or [] if isinstance(p, dict) and isinstance(p.get("text"), str))


def unquote(quote, raw):
    """A JavaScript string literal's text, in any of its three quotes; one JSON can't read (a raw newline, `\\d`)
    stays as written."""
    if quote != '"':
        raw = re.sub(r'(?<!\\)"', r'\\"', raw.replace("\\" + quote, quote))
    try:
        return json.loads(f'"{raw}"')
    except ValueError:
        return raw.replace('\\"', '"') if quote != '"' else raw


def command_of(code):
    """The shell command an `exec` script runs: its string literals, leaving out the helper's own source."""
    literals = [unquote(quote, raw) for quote, raw in STRING_LITERAL.findall(code)]
    commands = [s for s in literals if s and "tools.exec_command" not in s]
    return "\n".join(commands) or code


def usage_of(usage):
    def count(key):
        return usage[key] if isinstance(usage.get(key), int) else 0

    cached, written = count("cached_input_tokens"), count("cache_write_input_tokens")
    return {"input_tokens": max(count("input_tokens") - cached - written, 0), "cache_read_input_tokens": cached,
            "cache_creation_input_tokens": written, "output_tokens": count("output_tokens")}


def record(kind, at, thread, content, **message):
    return {"type": kind, "timestamp": at, "sessionId": thread, "message": {"content": content, **message}}


def entries(path):
    """The rollout's records as Claude-shaped dicts, in order."""
    thread = thread_id(path)
    pending = []
    for raw in json_lines(path):
        if not isinstance(raw, dict) or not isinstance(raw.get("payload"), dict):
            continue
        kind, payload, at = raw.get("type"), raw["payload"], raw.get("timestamp")
        if kind == "token_usage_record":
            reasoning_only = [record("assistant", at, thread, [])]
            pending = pending or reasoning_only
            for entry in pending:
                entry["message"]["id"] = payload.get("response_id")
                entry["message"]["usage"] = usage_of(payload.get("usage") or {})
                entry["message"]["model"] = payload.get("model")
            yield from pending
            pending = []
            continue
        out = None
        if kind == "event_msg" and payload.get("type") == "item_completed":
            item = payload.get("item") or {}
            if item.get("type") == "UserMessage":
                out = record("user", at, thread, text_parts(item.get("content")))
        elif kind == "event_msg" and payload.get("type") == "user_message":
            out = record("user", at, thread, payload.get("message") or "")
        elif kind == "response_item":
            out = from_response_item(payload, at, thread)
        if out is None:
            continue
        if out["type"] == "assistant":
            pending.append(out)
        else:
            yield from pending
            pending = []
            yield out
    yield from pending


def from_response_item(payload, at, thread):
    kind = payload.get("type")
    if kind == "message" and payload.get("role") == "assistant":
        return record("assistant", at, thread, [{"type": "text", "text": text_parts(payload.get("content"))}])
    if kind == "custom_tool_call":
        call = {"type": "tool_use", "id": payload.get("call_id"), "name": "Bash",
                "input": {"command": command_of(payload.get("input") or "")}}
        return record("assistant", at, thread, [call])
    if kind == "function_call":
        try:
            arguments = json.loads(payload.get("arguments") or "{}")
        except ValueError:
            arguments = {"arguments": payload.get("arguments")}
        call = {"type": "tool_use", "id": payload.get("call_id"), "name": payload.get("name") or "",
                "input": arguments if isinstance(arguments, dict) else {"arguments": arguments}}
        return record("assistant", at, thread, [call])
    if kind in ("custom_tool_call_output", "function_call_output"):
        result = {"type": "tool_result", "tool_use_id": payload.get("call_id"),
                  "content": text_parts(payload.get("output"))}
        return record("user", at, thread, [result])
    return None


def records(path):
    """The records of a transcript of either host, as Claude-shaped dicts."""
    return entries(path) if is_rollout(path) else json_lines(path)


def session_of(path):
    """The session id of a transcript: a rollout's thread id, a Claude transcript's file name."""
    return thread_id(path) if is_rollout(path) else os.path.basename(path)[: -len(".jsonl")]


def label_of(path, main):
    """The short name a report shows for a session or subagent: a thread id's last 8 characters (its first are
    the time it began), or a Claude id's first 8 (14 for a subagent)."""
    name = session_of(path)
    if is_rollout(path):
        return name[-8:]
    return name[:8] if main else name[:14]


def subagents_of(path):
    """The subagent transcripts of a session of either host, in order."""
    if is_rollout(path):
        return subagents(path)
    return sorted(glob(os.path.join(escape(os.path.splitext(path)[0]), "subagents", "*.jsonl")))


def subagents_not_given(path, paths):
    """subagents_of(path) less any already among paths, however each path is written."""
    given = {os.path.abspath(p) for p in paths}
    return [sub for sub in subagents_of(path) if os.path.abspath(sub) not in given]


def subagents(path):
    """The rollouts whose parent is this thread, found under the sessions folder the rollout is in (or beside it)."""
    root = os.path.dirname(os.path.abspath(path))
    folder = root
    while os.path.basename(folder) != "sessions" and os.path.dirname(folder) != folder:
        folder = os.path.dirname(folder)
    if os.path.basename(folder) == "sessions":
        root = folder
    thread = thread_id(path)
    return sorted(p for p in glob(os.path.join(escape(root), "**", "rollout-*.jsonl"), recursive=True)
                  if os.path.abspath(p) != os.path.abspath(path) and meta_of(p).get("parent_thread_id") == thread)
