#!/usr/bin/env python3
"""Brevity guard: nudge Claude when its last closing message to the developer ran long.

Runs on UserPromptSubmit. Reads the session transcript, takes the last finished turn's closing
message (the text after its last tool call) and counts its words outside fenced code. Over
MAX_WORDS, it adds context naming the count and the shape to use, so the next report is short.
It can't shrink a message already shown. Never blocks anything: on any error it stays silent and leaves a line in
<claude home>/guard-errors.log.
"""

import json
import os
import re
import sys

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.realpath(__file__))]
import claude_events  # noqa: E402

MAX_WORDS = 150
TAIL_BYTES = 2_000_000
FENCE = re.compile(r"^\s*(```|~~~).*?^\s*\1\s*$", re.S | re.M)


def entries(transcript_path):
    size = os.path.getsize(transcript_path)
    with open(transcript_path, "rb") as handle:
        handle.seek(max(0, size - TAIL_BYTES))
        lines = handle.read().decode("utf-8", errors="ignore").splitlines()
    for line in lines:
        try:
            yield json.loads(line)
        except json.JSONDecodeError:
            continue


def is_prompt(entry):
    if entry.get("type") != "user" or entry.get("isMeta"):
        return False
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, str):
        return True
    return isinstance(content, list) and not any(
        isinstance(block, dict) and block.get("type") == "tool_result" for block in content)


def closing_message(transcript_path):
    closing, last = [], ""
    for entry in entries(transcript_path):
        if is_prompt(entry):
            last = "\n".join(closing) or last
            closing = []
        elif entry.get("type") == "assistant":
            for block in (entry.get("message") or {}).get("content") or []:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use":
                    closing = []
                elif block.get("type") == "text":
                    closing.append(block.get("text", ""))
    return "\n".join(closing) or last


def word_count(text):
    return len(FENCE.sub("", text).split())


def main():
    payload = claude_events.read()
    transcript_path = payload.get("transcript_path")
    if not transcript_path or not os.path.exists(transcript_path):
        return
    words = word_count(closing_message(transcript_path))
    if words <= MAX_WORDS:
        return
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "UserPromptSubmit",
        "additionalContext": (
            f"Brevity guard: your last report to the developer ran {words} words; the cap is {MAX_WORDS}. "
            "Keep reports terse: fragments, no filler. At a checkpoint use the shape in implement's "
            "\"Checkpoint report\": a status line, at most five one-line changes, then the one decision needed; "
            "put tables and evidence in a run file and link it."),
    }}))


if __name__ == "__main__":
    claude_events.guarded("brevity-guard", main)
