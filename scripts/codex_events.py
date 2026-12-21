"""Decode Codex patch sections without applying them."""
from pathlib import Path
import re
import json
import os
import runpy
import subprocess
import sys
import tempfile


def edits(data, directory):
    lines = data["tool_input"]["command"].strip().splitlines()
    if lines[0] != "*** Begin Patch" or lines[-1] != "*** End Patch":
        raise ValueError("Incomplete patch")
    actions = []
    sections = iter(lines[1:-1])
    header = next(sections, None)
    while header is not None:
        match = re.fullmatch(r"\*\*\* (Add|Delete|Update) File: (.+)", header)
        if not match:
            raise ValueError("Unknown patch section")
        kind, path = match.groups()
        paths = [path]
        line = next(sections, None)
        if kind == "Update" and line and line.startswith("*** Move to: "):
            paths.append(line.removeprefix("*** Move to: "))
            line = next(sections, None)
        added = []
        changed = False
        while line is not None and not line.startswith("*** "):
            if kind == "Delete" or (kind == "Add" and not line.startswith("+")):
                raise ValueError("Unexpected patch body")
            if line.startswith("+"):
                added.append(line[1:])
                changed = True
            elif line.startswith("-"):
                changed = True
            elif line and not line.startswith((" ", "@@")):
                raise ValueError("Unknown patch line")
            line = next(sections, None)
        if kind == "Update" and not changed:
            raise ValueError("Empty update")
        if line == "*** End of File" and kind == "Update":
            line = next(sections, None)
        header = line
        for target in paths:
            if not target.strip() or target != target.strip():
                raise ValueError("Ambiguous path")
            resolved = Path(target).resolve()
            if not resolved.is_relative_to(Path.cwd()) or ".git" in resolved.parts:
                raise ValueError("Outside working directory")
            if resolved.parts[-2:] == (".claude", "workflow.json"):
                raise ValueError("Project settings require developer review")
            if directory and resolved.is_relative_to(Path(directory).resolve()):
                if resolved.name == "grades.md" or resolved.name.endswith(("-grade.md", "-implement.json")):
                    raise ValueError("Protected run state")
            content = {"file_path": str(Path(target).absolute()), "new_string": "\n".join(added), "old_string": ""}
            actions.append(dict(data, tool_name="Edit", tool_input=content))
    if not actions:
        raise ValueError("Empty patch")
    return actions


def startup(hooks, data):
    yield "Hand unsupported actions to Claude. Delivery unverified. Unattended automation blocked. Check /hooks."
    for name in ("jobs", "tidy"):
        result = subprocess.run([sys.executable, "-I", hooks / f"{name}.py", "remind"],
                                input=json.dumps(data), text=True, capture_output=True, timeout=15, check=True)
        if result.stdout:
            yield json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
    home = os.getenv("CLAUDE_HOME") or str(Path.home() / ".claude")
    update = runpy.run_path(str(hooks / "update-check.py"))
    if Path(home, "workflow-update-check.json").exists():
        message = update["release_message"](home, str(hooks.parent))
        if message:
            yield message


def transcript(rows):
    for row in rows:
        payload = row.get("payload") or {}
        if row.get("type") == "event_msg" and payload.get("type") == "token_count":
            usage = (payload.get("info") or {}).get("last_token_usage")
            if usage:
                yield {"type": "assistant", "message": {"usage": {"input_tokens": usage["input_tokens"]}}}
        if row.get("type") == "response_item" and payload.get("phase") == "final_answer":
            if payload.get("role") == "assistant" and payload.get("type") == "message":
                yield {"type": "user", "message": {"content": ""}}
                blocks = [{"type": "text", "text": item["text"]} for item in payload["content"]
                          if item.get("type") == "output_text"]
                yield {"type": "assistant", "message": {"content": blocks}}


def reminders(hooks, data):
    event = data["hook_event_name"]
    if event == "SessionStart":
        return "\n".join(startup(hooks, data))
    messages = []
    if event == "UserPromptSubmit":
        messages.append("Skills check: scan matching skills and prefer local skills on conflict.")
    if data.get("transcript_path"):
        rows = runpy.run_path(str(hooks / "brevity-guard.py"))["entries"](data["transcript_path"])
        with tempfile.NamedTemporaryFile(mode="w") as tmp:
            for item in transcript(rows):
                print(json.dumps(item), file=tmp)
            tmp.flush()
            for name in (["brevity", "context"] if messages else ["context"]):
                result = subprocess.run([sys.executable, "-I", hooks / f"{name}-guard.py"],
                                        input=json.dumps(dict(data, transcript_path=tmp.name)),
                                        text=True, capture_output=True, timeout=10, check=True)
                if result.stdout:
                    messages.append(json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"])
    return "\n".join(messages)


def session_matches(data):
    path = data.get("transcript_path")
    if not path:
        return False
    session = data["session_id"]
    if "CODEX_THREAD_ID" not in os.environ:
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        try:
            relative = Path(path).resolve(strict=True).relative_to((home / "sessions").resolve())
        except (OSError, ValueError):
            return False
        if len(relative.parts) != 4 or not relative.match(f"rollout-*-{session}.jsonl"):
            return False
    with open(path) as stream:
        row = json.loads(stream.readline())
    meta = row["payload"]
    return (row["type"] == "session_meta" and meta["id"] == data["session_id"]
            and meta["source"] in ("cli", "vscode")
            and "subagent" not in str(meta.get("thread_source")).lower()
            and not meta.get("agent_id") and not meta.get("agent_nickname"))
