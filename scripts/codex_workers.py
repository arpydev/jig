"""One supervised Desktop launch. Only a terminal operator can arm the guard."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from uuid import UUID


SPAWN = "collaborationspawn_agent"
WAIT = "collaborationwait_agent"


def home():
    return Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").resolve()


def grant(parent):
    if str(UUID(parent)) != parent:
        raise ValueError("Invalid parent")
    return home() / "jig-workers" / parent


def scope(note):
    root = Path.cwd()
    path = root / note
    if (not re.fullmatch(r"[\w.][\w./-]*-handoff\.md", note)
            or path.resolve(strict=True) != path or not path.is_relative_to(root)):
        raise ValueError("Expected a relative handoff inside the worktree")
    if not (root / ".git").exists():
        raise ValueError("Run from the worktree root")
    branch = subprocess.check_output(["git", "symbolic-ref", "HEAD"], text=True, timeout=5).strip()
    return dict(worktree=str(root), branch=branch, digest=hashlib.sha256(path.read_bytes()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    arm = commands.add_parser("arm")
    arm.add_argument("parent")
    arm.add_argument("task")
    arm.add_argument("handoff")
    commands.add_parser("disarm").add_argument("parent")
    args = parser.parse_args()
    folder = grant(args.parent)
    if args.action == "disarm":
        (folder / "grant.json").unlink(missing_ok=True)
        return
    if not re.fullmatch(r"[a-z][a-z0-9_]*", args.task):
        parser.error("Invalid worker task name")
    data = dict(scope(args.handoff), task=args.task, note=args.handoff, expires=time.time() + 300)
    folder.mkdir(mode=0o700, parents=True)
    with (folder / "grant.json").open("x") as stream:
        json.dump(data, stream)
    print("One supervised launch armed for five minutes.")


def metadata(data, thread):
    from codex_events import in_sessions, session_meta

    if str(UUID(thread)) != thread or os.getenv("CODEX_THREAD_ID", thread) != thread:
        raise ValueError("Worker thread mismatch")
    if not in_sessions(data["transcript_path"], thread):
        raise ValueError("Unexpected rollout")
    meta = session_meta(data["transcript_path"], thread)
    if not meta or meta["cwd"] != data["cwd"]:
        raise ValueError("Unconfirmed rollout")
    return meta


def parent_action(data, record, launch, run_guard):
    from codex_events import session_matches

    parent = data["session_id"]
    meta = metadata(data, parent)
    if (not session_matches(data) or meta.get("thread_source") != "agent_created_thread"
            or meta.get("session_id") != parent or meta.get("parent_thread_id")):
        return "Unconfirmed Desktop parent: arm a chat that another Codex chat created."
    args = data["tool_input"]
    spawning = data["tool_name"] == SPAWN
    if spawning:
        if (set(args) != {"task_name", "fork_turns", "message"} or args["task_name"] != record["task"]
                or args["fork_turns"] != "none" or not isinstance(args["message"], str) or not args["message"]):
            return "Expected one fresh supervised worker"
    else:
        timeout = args.get("timeout_ms", 30000)
        if set(args) - {"timeout_ms"} or type(timeout) is not int or not 10000 <= timeout <= 3600000:
            return "Invalid wait arguments"
    if data["hook_event_name"] == "PostToolUse":
        return None if launch.is_file() else "No supervised launch"
    reason = run_guard("stage", data) or run_guard("run", data)
    if reason:
        return reason
    if spawning:
        launch.touch(exist_ok=False)
    elif not launch.is_file():
        return "No supervised launch"


def is_supervised_worker(data, task):
    parent, child = data["session_id"], data["agent_id"]
    meta = metadata(data, child)
    spawn = meta["source"]["subagent"]["thread_spawn"]
    expected = dict(session_id=parent, parent_thread_id=parent, thread_source="subagent")
    return (child != parent and all(meta[key] == value for key, value in expected.items())
            and spawn["parent_thread_id"] == parent and spawn["depth"] == 1 and spawn["agent_path"] == "/root/" + task)


def shell_command(data):
    args = data["tool_input"]
    return args.get("command") if data["tool_name"] == "Bash" and set(args) <= {"command", "description"} else None


def guard_worker(data, run_guard, check_tool):
    from codex_events import edits

    reason = run_guard("stage", data)
    if reason:
        return reason
    action = dict(data, session_id=data["agent_id"], _runs={})
    checked = []
    if data["tool_name"] == "apply_patch":
        checked = edits(action)
    elif shell_command(data) is not None:
        checked = [action]
    return next(filter(None, map(check_tool, checked)), None)


def child_action(data, record, folder, run_guard, check_tool):
    if not is_supervised_worker(data, record["task"]):
        return "Unconfirmed supervised worker"
    child = data["agent_id"]
    binding = folder / "child"
    handoff = "cat " + record["note"]
    command = shell_command(data)
    read = command in (handoff, "pwd", "git branch --show-current")
    post = data["hook_event_name"] == "PostToolUse"
    first = not binding.exists()
    if first and (post or command != handoff):
        return "Read the assigned handoff first"
    if not first and binding.read_text() != child:
        return "Different worker"
    if post:
        return None if read else "Unexpected worker action"
    reason = guard_worker(data, run_guard, check_tool)
    if reason:
        return reason
    if not read:
        return "Unsupported shell command" if data["tool_name"] == "Bash" else "Supervised workers are read-only"
    if first:
        with binding.open("x") as stream:
            stream.write(child)


def supervise(data, run_guard, check_tool):
    if data["hook_event_name"] not in ("PreToolUse", "PostToolUse") or not isinstance(data["tool_input"], dict):
        return "Unsupported supervised event"
    folder = grant(data["session_id"])
    record = json.loads((folder / "grant.json").read_text())
    worker = data.get("agent_id") or data.get("agent_type")
    returning = data["hook_event_name"] == "PostToolUse" and data["tool_name"] == WAIT and not worker
    expired = record["expires"] <= time.time() and not returning
    if expired or not scope(record["note"]).items() <= record.items():
        return "Expired or changed worker authorization"
    launch = folder / "launch"
    if worker:
        if not launch.is_file():
            return "No supervised launch"
        return child_action(data, record, folder, run_guard, check_tool)
    return parent_action(data, record, launch, run_guard)


if __name__ == "__main__":
    main()
