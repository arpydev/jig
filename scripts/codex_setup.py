"""Manage Jig's per-project commands in the Codex user hook file."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


GUARD = Path(__file__).resolve().with_name("codex_guard.py")
EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse")


def project_root():
    common = subprocess.check_output(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], text=True)
    return Path(common.rstrip("\n")).resolve().parent


def check_packs():
    home = Path(os.getenv("CLAUDE_HOME") or Path.home() / ".claude")
    packs = home / "workflow-packs"
    if not packs.exists():
        return
    installed = Path(os.getenv("OUTBOUND_CHECKS_DIR") or home / "hooks/outbound-checks")
    for line in packs.read_text().splitlines():
        if not line.strip():
            continue
        pack = Path(line.strip()).expanduser()
        if not pack.is_dir():
            raise ValueError("An installed Jig pack is unavailable")
        manifest = pack / "hooks/hooks.json"
        if manifest.is_file():
            for name in json.loads(manifest.read_text()).get("files", []):
                if name.startswith("outbound-checks/"):
                    target = installed / Path(name).name
                    if not target.is_file() or not target.samefile(manifest.parent / name):
                        raise ValueError(f"Missing pack check {name}. Repair the pack in Claude.")


def revision():
    hooks = GUARD.parents[1] / "hooks"
    sources = [GUARD, Path(__file__), GUARD.with_name("codex_events.py"), GUARD.with_name("codex_workers.py"), hooks / "hooks.json"]
    sources.extend(hooks / name for name in json.loads(sources[-1].read_text())["files"])
    digest = hashlib.sha256()
    for source in sources:
        digest.update(source.read_bytes())
    return digest.hexdigest()


def managed(item, root):
    try:
        args = shlex.split(item.get("command", ""))
    except ValueError:
        return False
    return (len(args) == 7 and args[1] == "-I" and Path(args[2]).name == GUARD.name
            and args[3:6] == ["--jig-project", str(root), "--revision"])


def configure(config, root, remove):
    hooks = config.setdefault("hooks", {})
    if not remove:
        command = shlex.join([sys.executable, "-I", str(GUARD), "--jig-project", str(root), "--revision", revision()])
    for event in EVENTS:
        groups = hooks.setdefault(event, [])
        for group in groups.copy():
            items = group["hooks"]
            remaining = [item for item in items if not managed(item, root)]
            if remaining != items:
                if remaining:
                    group["hooks"] = remaining
                else:
                    groups.remove(group)
        if not remove:
            groups.append({"hooks": [{"type": "command", "command": command, "timeout": 30}]})
        if not groups:
            del hooks[event]


def save(path, config):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as tmp:
        json.dump(config, tmp, indent=2)
        tmp.write("\n")
    os.replace(tmp.name, path)


def doctor(config, root):
    expected = {}
    configure(expected, root, False)
    for event in EVENTS:
        groups = config.get("hooks", {}).get(event, [])
        actual = [group for group in groups if any(managed(item, root) for item in group["hooks"])]
        if actual != expected["hooks"][event]:
            raise ValueError(f"{event} registration missing, duplicated or changed. Run install and review /hooks.")
    command = expected["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    with tempfile.TemporaryDirectory() as tmp:
        transcript = Path(tmp) / "sessions/2026/12/21/rollout-date-doctor.jsonl"
        transcript.parent.mkdir(parents=True)
        meta = dict(id="doctor", source="vscode", thread_source="agent_created_thread")
        transcript.write_text(json.dumps({"type": "session_meta", "payload": meta}))
        env = dict(os.environ, CODEX_HOME=tmp, CLAUDE_HOME=tmp, HOME=tmp)
        env.pop("CODEX_THREAD_ID", None)
        env.pop("CODEX_SESSION_ID", None)
        for tool, fields, denied in [("pwd", {}, False), ("touch blocked", {}, True),
                                     ("pwd", {"agent_id": "worker"}, True)]:
            payload = dict(hook_event_name="PreToolUse", session_id="doctor", transcript_path=str(transcript),
                           cwd=str(Path.cwd()), tool_name="Bash", tool_input={"command": tool})
            result = subprocess.run(shlex.split(command), input=json.dumps(payload | fields), env=env,
                                    capture_output=True, text=True, timeout=30, check=True)
            output = json.loads(result.stdout or "{}")
            if denied:
                if output.get("hookSpecificOutput", {}).get("permissionDecision") != "deny":
                    raise ValueError("Expected denial in offline replay")
            elif output:
                raise ValueError(f"Unexpected decision for pwd: {output}")
    print("Registration and offline replay passed. Review /hooks in a fresh session.")
    sys.exit("Interactive and worker delivery unverified. Unattended automation blocked.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "update", "remove", "doctor"))
    action = parser.parse_args().action
    root = project_root()
    path = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "hooks.json"
    if path.is_symlink():
        raise ValueError("Refusing to replace a symlinked hooks.json")
    config = json.loads(path.read_text()) if path.exists() else {}
    if action != "remove":
        check_packs()
    if action == "doctor":
        doctor(config, root)
    installed = any(managed(item, root) for event in EVENTS for group in config.get("hooks", {}).get(event, [])
                    for item in group["hooks"])
    if action == "update" and not installed:
        raise ValueError("Project is not installed")
    if action == "remove" and not installed:
        return
    if action != "remove":
        if not isinstance(json.loads((root / ".claude/workflow.json").read_text()), dict):
            raise ValueError("Invalid Jig project settings")
    configure(config, root, action == "remove")
    save(path, config)
    print(f"{action} {root} in {path}. Review /hooks in a fresh Codex session. Delivery unverified.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
        sys.exit(f"Jig Codex setup failed: {error}")
