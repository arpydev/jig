"""Decode Codex patch sections without applying them."""
from pathlib import Path
import re
import json
import os
import runpy
import subprocess
import sys
import tempfile


DEVELOPER_SETTINGS = ("workflow.json", "settings.json", "settings.local.json")
DEVELOPER_THREADS = ("user", "agent_created_thread")


class Refused(Exception):
    """A denial whose reason is safe to show."""

    def __init__(self, reason):
        super().__init__(reason)
        self.shown = reason


def patch_targets(data):
    """Every path a patch names, read loosely so a patch for another project never fails here."""
    fields = data.get("tool_input")
    text = fields.get("command") if isinstance(fields, dict) else None
    if data["hook_event_name"] != "PreToolUse" or data.get("tool_name") != "apply_patch" or not isinstance(text, str):
        return []
    paths = re.findall(r"^\s*\*\*\* (?:(?:Add|Delete|Update) File|Move to): (.+)$", text, re.M)
    return [Path(data["cwd"]) / path.strip() for path in paths]


def section_body(kind, line, lines):
    found = []
    while line is not None and not line.startswith("*** "):
        if kind == "Delete" or (kind == "Add" and not line.startswith("+")):
            raise ValueError("Unexpected patch body")
        if line and not line.startswith(("+", "-", " ", "@@")):
            raise ValueError("Unknown patch line")
        found.append(line)
        line = next(lines, None)
    if kind == "Update":
        if not any(item.startswith(("+", "-")) for item in found):
            raise ValueError("Empty update")
        if line == "*** End of File":
            line = next(lines, None)
    changed = ["\n".join(item[1:] for item in found if item.startswith(sign)) for sign in "+-"]
    return changed, line


def sections(command):
    lines = [line.removesuffix("\r") for line in command.strip().split("\n")]
    if lines[0] != "*** Begin Patch" or lines[-1] != "*** End Patch":
        raise ValueError("Incomplete patch")
    lines = iter(lines[1:-1])
    header = next(lines, None)
    while header is not None:
        match = re.fullmatch(r"\*\*\* (Add|Delete|Update) File: (.+)", header)
        if not match:
            raise ValueError("Unknown patch section")
        kind, path = match.groups()
        paths = [path]
        line = next(lines, None)
        if kind == "Update" and line and line.startswith("*** Move to: "):
            paths.append(line.removeprefix("*** Move to: "))
            line = next(lines, None)
        changed, header = section_body(kind, line, lines)
        yield paths, *changed


def stage_files(data):
    if not data["_directory"]:
        return set()
    runs = (Path(data["_directory"]) / "runs").resolve()
    return {runs / f"{ticket}{suffix}" for ticket in data["_runs"] for suffix in ("-handoff.md", ".md")}


def protected(name, runs):
    if name == "grades.md" or name.endswith(("-grade.md", "-implement.json", "-state.json")):
        return True
    diagrams = {f"{ticket}-{kind}.json" for ticket in runs for kind in ("plan", "proof")}
    return name.endswith(("-plan.json", "-proof.json")) and name not in diagrams


def in_codex_folder(path, checkout):
    return any(part.name.casefold() == ".codex" and part.parent.resolve().is_relative_to(checkout)
               for part in (path, *path.parents))


def names_settings(path):
    name, folder = path.name.casefold(), path.parent.name.casefold()
    return (name in (".claude", ".jig") or folder == ".claude" and name in DEVELOPER_SETTINGS
            or folder == ".jig" and name == "workflow.json")


def project_folders(name, checkout):
    cwd = Path.cwd()
    return [folder / name for folder in (cwd, *cwd.parents) if folder.is_relative_to(checkout)]


def under_codex_target(resolved, checkout):
    target = Path(str(resolved).casefold())
    return any(target.is_relative_to(str(folder.resolve()).casefold())
               for folder in project_folders(".codex", checkout))


def settings_targets(checkout):
    folders = project_folders(".claude", checkout)
    files = [folder / name for folder in folders for name in DEVELOPER_SETTINGS]
    files += [folder / "workflow.json" for folder in project_folders(".jig", checkout)]
    return {str(path.resolve()).casefold() for path in folders + files}


def check_project_file(resolved, written):
    from codex_setup import guard_folders

    cwd = Path.cwd()
    checkout = next((folder for folder in (cwd, *cwd.parents) if (folder / ".git").exists()), cwd)
    paths = (resolved, written, written.parent.resolve() / written.name)
    if str(resolved).casefold() in settings_targets(checkout) or any(map(names_settings, paths)):
        raise Refused("Project settings require developer review.")
    if under_codex_target(resolved, checkout) or any(in_codex_folder(path, checkout) for path in paths):
        raise Refused("Codex project config requires developer review.")
    if any(resolved.is_relative_to(folder) for folder in guard_folders()):
        raise Refused("This checkout runs the Codex guards. Change them from a linked worktree.")


def check_target(target, data):
    if not target.strip() or target != target.strip():
        raise ValueError("Ambiguous path")
    resolved = Path(target).resolve()
    guarded = protected(resolved.name, data["_runs"])
    if resolved in stage_files(data) and not guarded:
        return
    if not resolved.is_relative_to(Path.cwd()) or ".git" in resolved.parts:
        raise Refused("Outside working directory.")
    check_project_file(resolved, Path(target).absolute())
    directory = data["_directory"]
    if directory and resolved.is_relative_to(Path(directory).resolve()) and guarded:
        raise Refused("Protected run state.")


def edits(data):
    actions = []
    for paths, added, removed in sections(data["tool_input"]["command"]):
        for target in paths:
            check_target(target, data)
            content = {"file_path": str(Path(target).absolute()), "new_string": added, "old_string": removed}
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


def session_meta(path, session):
    """The rollout's opening record, or None when it belongs to another session."""
    with open(path) as stream:
        row = json.loads(stream.readline())
    if row["type"] != "session_meta" or row["payload"]["id"] != session:
        return None
    return row["payload"]


def in_sessions(path, session):
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        relative = Path(path).resolve(strict=True).relative_to((home / "sessions").resolve())
    except (OSError, ValueError):
        return False
    return len(relative.parts) == 4 and relative.match(f"rollout-*-{session}.jsonl")


def session_matches(data):
    path = data.get("transcript_path")
    if not path or ("CODEX_THREAD_ID" not in os.environ and not in_sessions(path, data["session_id"])):
        return False
    meta = session_meta(path, data["session_id"])
    return bool(meta and meta["source"] in ("cli", "vscode")
                and meta.get("thread_source") in DEVELOPER_THREADS
                and not meta.get("agent_id") and not meta.get("agent_nickname"))
