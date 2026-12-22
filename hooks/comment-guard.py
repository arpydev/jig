#!/usr/bin/env python3
"""Comment guard (PreToolUse on Write and Edit): no new comments in code, in any repository.

A Write or Edit that adds a comment line to a code file is denied (codebase-design: names, types and
tests carry the meaning; a decision goes to an ADR). Comment lines are found by setup-workflow's
ratchet.py, the parser the `comments` ratchet rule and check.sh use, so a write this allows never
fails that check later. Keeping or removing an existing comment is allowed.

Never breaks a session: any error allows the call and leaves a line in <claude home>/guard-errors.log.
"""
import importlib.util
import json
import os
import sys
import tempfile
from collections import Counter

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.realpath(__file__))]
import claude_events  # noqa: E402
try:
    import override
except Exception:
    override = None

RATCHET = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))),
                       "skills", "setup-workflow", "scripts", "ratchet.py")


def load_ratchet():
    spec = importlib.util.spec_from_file_location("ratchet", RATCHET)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def comment_lines(ratchet, text, ext):
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "snippet" + ext)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        numbers = ratchet.file_comments(path)
    lines = text.splitlines()
    return Counter(lines[n - 1].strip() for n in numbers)


def added_comment(tool, tool_input):
    path = os.path.realpath(os.path.expanduser(tool_input.get("file_path") or ""))
    ext = os.path.splitext(path)[1]
    ratchet = load_ratchet()
    if ext not in ratchet.HASH | ratchet.SLASH:
        return None
    if tool == "Write":
        new, old = tool_input.get("content") or "", ""
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                old = fh.read()
    else:
        new, old = tool_input.get("new_string") or "", tool_input.get("old_string") or ""
    extra = comment_lines(ratchet, new, ext) - comment_lines(ratchet, old, ext)
    return next(iter(extra), None)


def main():
    data = claude_events.read()
    tool = data.get("tool_name", "")
    if tool not in ("Write", "Edit"):
        return
    added = added_comment(tool, data.get("tool_input") or {})
    if added and not (override and override.lifted(data, "comment-guard", "no-comments")):
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                f"comment-guard: no comments (codebase-design): this adds `{added[:80]}`. Let a name carry it; "
                "say what a test pins in its name; move a decision to an ADR; file an issue for a known gap."
                + (override.note("comment-guard", "no-comments") if override else "")),
        }}))


if __name__ == "__main__":
    claude_events.guarded("comment-guard", main, BaseException)
