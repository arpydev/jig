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
sys.path.append(str(GUARD.parents[1] / "hooks"))
sys.path.append(str(GUARD.parents[1] / "skills/implement-spec/scripts"))
import jig  # noqa: E402

EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse")
TRUSTED_SKILLS = ("diagram", "grade-run", "implement", "implement-spec", "knowledge-map", "retro", "setup-workflow")
LIMITS = """Codex can't do these here, so the developer or Claude does them:
- approval before an outward action: denied, never asked
- commits and pushes, running checks, and any other shell write: denied
- shell commands run from outside the project folder: not checked
- unattended runs, and workers beyond one supervised reader: blocked"""


def project_root():
    common = subprocess.check_output(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], text=True)
    return Path(common.rstrip("\n")).resolve().parent


def check_settings(root):
    import resolve

    try:
        path = resolve.settings_file(root)
    except resolve.Conflict as error:
        raise ValueError(str(error)) from error
    if not path or resolve.read(path) is None:
        raise ValueError("Missing or invalid Jig project settings")


def claude_home():
    return Path(os.getenv("CLAUDE_HOME") or Path.home() / ".claude")


def pack_files():
    """(pack, its hooks folder, its hook files) for each installed pack."""
    packs = claude_home() / "workflow-packs"
    if not packs.exists():
        return
    for line in packs.read_text().splitlines():
        if not line.strip():
            continue
        pack = Path(line.strip()).expanduser()
        if not pack.is_dir():
            raise ValueError("An installed Jig pack is unavailable")
        manifest = pack / "hooks/hooks.json"
        if manifest.is_file():
            yield pack, manifest.parent, json.loads(manifest.read_text()).get("files", [])


def check_packs():
    installed = Path(os.getenv("OUTBOUND_CHECKS_DIR") or claude_home() / "hooks/outbound-checks")
    for _, hooks, names in pack_files():
        for name in names:
            if name.startswith("outbound-checks/"):
                target = installed / Path(name).name
                if not target.is_file() or not target.samefile(hooks / name):
                    raise ValueError(f"Missing pack check {name}. Repair the pack in Claude.")


def limits():
    skipped = [f"{pack.name}/{name}" for pack, _, names in pack_files()
               for name in names if not name.startswith("outbound-checks/")]
    if not skipped:
        return LIMITS
    return f"{LIMITS}\n- pack hooks that don't run in Codex: {', '.join(skipped)}"


def script_folders():
    return [GUARD.parents[1] / "skills" / skill / "scripts" for skill in TRUSTED_SKILLS]


def guard_folders():
    """The folders holding the code a registered command runs."""
    return [GUARD.parent, GUARD.parents[1] / "hooks", *script_folders(), Path(jig.program()).parent.resolve()]


def revision():
    hooks = GUARD.parents[1] / "hooks"
    sources = [GUARD, Path(__file__), GUARD.with_name("codex_events.py"), GUARD.with_name("codex_workers.py"), hooks / "hooks.json"]
    sources.extend(hooks / name for name in json.loads(sources[-1].read_text())["files"])
    for scripts in script_folders():
        sources.extend(sorted(path for path in scripts.glob("*") if path.suffix in (".py", ".mjs")))
    digest = hashlib.sha256()
    for source in (*sources, Path(jig.program())):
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


def replay(command, env, payload, denied=False):
    result = subprocess.run(shlex.split(command), input=json.dumps(payload), env=env, cwd=payload["cwd"],
                            capture_output=True, text=True, timeout=30, check=True)
    output = json.loads(result.stdout or "{}")
    if denied:
        if output.get("hookSpecificOutput", {}).get("permissionDecision") != "deny":
            raise ValueError("Expected denial in offline replay")
    elif output:
        raise ValueError(f"Unexpected decision for {payload['tool_name']}: {output}")


def replay_worker(home, env):
    env = {key: value for key, value in env.items() if not key.startswith("GIT_")}
    repo = home / "project"
    subprocess.run(["git", "init", "-q", "--template=", repo], env=env, check=True, timeout=10)
    (repo / ".claude").mkdir()
    (repo / ".claude/workflow.json").write_text('{"runData":".jig"}')
    note = "doctor-handoff.md"
    (repo / note).write_text("Offline worker check")
    parent = "11111111-1111-4111-8111-111111111111"
    child = "22222222-2222-4222-8222-222222222222"
    config = {}
    configure(config, repo, False)

    def event(tool, args, worker=False, post=False, denied=False):
        thread = child if worker else parent
        path = home / f"sessions/2026/12/22/rollout-test-{thread}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        meta = dict(id=thread, session_id=parent, cwd=str(repo), source="vscode", thread_source="agent_created_thread")
        name = "PostToolUse" if post else "PreToolUse"
        data = dict(hook_event_name=name, transcript_path=str(path), session_id=parent, cwd=str(repo),
                    tool_name=tool, tool_input=args)
        if worker:
            spawn = dict(parent_thread_id=parent, depth=1, agent_path="/root/doctor")
            meta.update(parent_thread_id=parent, thread_source="subagent", source={"subagent": {"thread_spawn": spawn}})
            data["agent_id"] = child
        path.write_text(json.dumps(dict(type="session_meta", payload=meta)))
        replay(config["hooks"][name][0]["hooks"][0]["command"], env, data, denied)

    spawn = dict(task_name="doctor", fork_turns="none", message="Read the handoff")
    event("collaborationspawn_agent", spawn, denied=True)
    subprocess.run([sys.executable, "-I", GUARD.with_name("codex_workers.py"), "arm", parent, "doctor", note],
                   env=env, cwd=repo, capture_output=True, check=True, timeout=10)
    event("collaborationspawn_agent", spawn)
    event("collaborationwait_agent", {})
    event("Bash", {"command": "cat " + note}, worker=True)
    event("Bash", {"command": "cat " + note}, worker=True, post=True)
    event("Bash", {"command": "touch blocked"}, worker=True, denied=True)


def doctor(config, root):
    expected = {}
    configure(expected, root, False)
    for event in EVENTS:
        groups = config.get("hooks", {}).get(event, [])
        actual = [group for group in groups if any(managed(item, root) for item in group["hooks"])]
        if actual != expected["hooks"][event]:
            raise ValueError(f"{event} registration missing, duplicated or changed. Run install and review /hooks.")
    command = expected["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    with tempfile.TemporaryDirectory() as folder:
        tmp = os.path.realpath(folder)
        transcript = Path(tmp) / "sessions/2026/12/21/rollout-date-doctor.jsonl"
        transcript.parent.mkdir(parents=True)
        meta = dict(id="doctor", source="vscode", thread_source="agent_created_thread")
        transcript.write_text(json.dumps({"type": "session_meta", "payload": meta}))
        env = dict(os.environ, CODEX_HOME=tmp, CLAUDE_HOME=tmp, HOME=tmp, JIG_BIN_DIR=os.path.dirname(jig.program()))
        env.pop("CODEX_THREAD_ID", None)
        env.pop("CODEX_SESSION_ID", None)
        for tool, fields, denied in [("pwd", {}, False), ("touch blocked", {}, True),
                                     ("pwd", {"agent_id": "worker"}, True)]:
            payload = dict(hook_event_name="PreToolUse", session_id="doctor", transcript_path=str(transcript),
                           cwd=str(Path.cwd()), tool_name="Bash", tool_input={"command": tool})
            replay(command, env, payload | fields, denied)
        replay_worker(Path(tmp), env)
    print("Registration and offline replay passed.")
    print("Supervised worker offline replay passed.")
    print("Live delivery in this session is unchecked. Review /hooks in a fresh session.")
    print(limits())
    sys.exit("Unattended automation blocked.")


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
        check_settings(root)
    configure(config, root, action == "remove")
    save(path, config)
    print(f"{action} {root} in {path}. Review /hooks in a fresh Codex session. Delivery unverified.")
    if action != "remove":
        print(limits())


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
        sys.exit(f"Jig Codex setup failed: {error}")
