"""Translate Codex hook input to Jig decisions. Never execute the requested tool."""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import runpy
import sys
import subprocess
import shlex

sys.path.insert(0, str(Path(__file__).resolve().parent))


HOOKS = Path(__file__).resolve().parents[1] / "hooks"


class IdentityError(ValueError):
    pass


def normalize(data):
    from codex_events import edits, session_matches

    if not re.fullmatch(r"[\w.-]+", data["session_id"]) or not Path(data["cwd"]).is_absolute():
        raise ValueError("Invalid session or directory")
    os.chdir(data["cwd"])
    run = runpy.run_path(str(HOOKS / "run-guard.py"))
    if sys.argv[1:]:
        if len(sys.argv) != 5 or sys.argv[1] != "--jig-project" or sys.argv[3] != "--revision":
            raise ValueError("Unknown registration")
        if run["main_checkout"](data["cwd"]) != sys.argv[2]:
            return []
        from codex_setup import revision, check_packs
        check_packs()
        if revision() != sys.argv[4]:
            raise ValueError("Changed guard definitions")
        if not (Path(sys.argv[2]) / ".claude/workflow.json").is_file():
            raise ValueError("Missing project settings")
    root, settings = run["settings"](data["cwd"])
    if settings is None and root is None:
        return []
    if not isinstance(settings, dict):
        raise ValueError("Invalid project settings")
    if not root:
        return []
    data["_runs"] = {}
    directory = run["run_data"](root, settings)
    if directory:
        for path in (Path(directory) / "runs").glob("*-implement.json"):
            with path.open() as stream:
                state = json.load(stream)
                if not isinstance(state, dict):
                    raise ValueError("Invalid stage")
                if data["session_id"] in state.get("sessions", []):
                    ticket = path.name.removesuffix("-implement.json")
                    data["_runs"][ticket] = state
                    branch = state.get("owner", {}).get("branch") or ""
                    phase = state.get("phase", "")
                    if (re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", ticket)
                            and re.fullmatch(r"[\w./-]+", branch) and re.fullmatch(r"[a-z]+", phase)):
                        data["_resume"] = (
                            f" Resume {ticket} ({phase}, branch {branch}) in the recorded worktree. "
                            f"After Jig hands ownership to Claude, run stage.py start {ticket} "
                            f"and read {ticket}-handoff.md and {ticket}.md. Recheck the project gate.")
    installed = Path(run["claude_home"]()) / "hooks/outbound-checks"
    checks = Path(os.environ.setdefault("OUTBOUND_CHECKS_DIR", str(installed if installed.exists() else HOOKS / "outbound-checks")))
    if not checks.is_dir() or not (HOOKS / "override.py").is_file():
        raise ValueError("Missing Jig controls")
    if checks in (installed, HOOKS / "outbound-checks"):
        for name in ("public-push", "knowledge", "brevity"):
            if not (checks / f"{name}.py").is_file():
                raise ValueError("Missing outbound check")
    from codex_workers import SPAWN, WAIT
    data["_supervised"] = bool(data.get("agent_id") or data.get("agent_type") or data.get("tool_name") in (SPAWN, WAIT))
    if data["_supervised"]:
        data["_directory"] = str(directory) if directory else None
        return [data]
    if "CODEX_THREAD_ID" in os.environ and data["session_id"] != os.environ["CODEX_THREAD_ID"]:
        raise IdentityError("Thread identity mismatch")
    if not session_matches(data):
        raise IdentityError("Unconfirmed session transcript")
    if data["hook_event_name"] in ("UserPromptSubmit", "PostToolUse", "SessionStart"):
        return [data]
    if data["hook_event_name"] == "PreToolUse" and data["tool_name"] == "apply_patch":
        return edits(data, directory)
    if data["hook_event_name"] != "PreToolUse" or not isinstance(data["tool_input"], dict):
        raise ValueError("Invalid tool")
    if data["tool_name"] == "Bash" and set(data["tool_input"]) - {"command", "description"}:
        raise ValueError("Unmapped shell input")
    if data["tool_name"] != "Bash" and not data["tool_name"].startswith("mcp__plugin_atlassian_atlassian__"):
        raise ValueError("Unsupported event")
    return [data]


def run_guard(name, data):
    output, errors = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
        sys.stdin = io.StringIO(json.dumps(data))
        try:
            module = runpy.run_path(str(HOOKS / f"{name}-guard.py"))
            if name != "zsh":
                module["main"]()
        except SystemExit as error:
            if error.code == 2:
                return errors.getvalue() or f"{name} blocked"
            if error.code != 0 or name != "zsh":
                raise RuntimeError(name) from error
    if output.getvalue():
        result = json.loads(output.getvalue())["hookSpecificOutput"]
        if result["permissionDecision"] not in ("deny", "ask"):
            raise ValueError(name)
        reason = result["permissionDecisionReason"] or name
        if result["permissionDecision"] == "ask":
            reason = re.sub(r"Approve[^.]*\.", "", reason).strip()
        return reason


SKILLS = HOOKS.parent / "skills"
LEDGER = SKILLS / "grade-run/scripts/ledger.py"


def gate(name):
    try:
        result = subprocess.run([sys.executable, "-I", LEDGER, "gate", name], timeout=10,
                                capture_output=True, text=True, check=True)
    except (OSError, subprocess.SubprocessError) as error:
        print(f"Project ledger unavailable ({error}). Stop for the developer.", file=sys.stderr)
        return "wait"
    if name == "layer" and result.stdout.strip() == "go":
        return "go"
    return "wait"


def checkpoint(action):
    command = action["tool_input"]["command"]
    session = action["session_id"]
    expanded = command.replace('"$CODEX_THREAD_ID"', session)
    if re.fullmatch(r"[\w./' -]+", expanded):
        args = shlex.split(expanded)
        if (len(args) == 5 and args[:2] == ["python3", "-I"] and args[3] == "gate"
                and Path(args[2]).resolve() == Path(__file__).resolve()):
            return None
        if (len(args) >= 6 and args[0] == "python3"
                and Path(args[1]).resolve() == SKILLS / "implement/scripts/stage.py"
                and re.fullmatch(r"[A-Za-z0-9][\w.-]*", args[3])):
            operation, ticket = args[2:4]
            identity = ["--session", session]
            if operation in ("start", "check") and args[4:] == identity:
                return None
            state = action["_runs"].get(ticket, {})
            owner = state.get("owner", {})
            if (operation != "advance" or owner.get("host") != "codex"
                    or owner.get("worktree") != action["cwd"]):
                return "Unsupported workflow transition"
            phase = state.get("phase")
            if phase == "deploy" and args[4:] == ["verify", *identity]:
                return None
            if len(args) == 9 and args[5:8] == [*identity, "--to"]:
                if phase in ("grill", "plan", "build", "verify"):
                    name = phase if phase in ("grill", "plan") else "layer"
                    if gate(name) != "go":
                        return f"Project gate {name}: wait for the developer"
                    if phase == "build" and args[4] in ("deploy", "verify") and args[8] in ("codex", "claude"):
                        return None
                    if phase == "verify" and args[4] == "review" and args[8] == "claude":
                        return None
            return "Unsupported workflow transition"
    if not re.fullmatch(r"(pwd|git (status|diff|log)|(?:ls|cat|head|tail|rg)(?: [\w./][\w./-]*)*)", command):
        return "Unsupported shell command"


def evaluate(actions):
    for action in actions:
        if action["_supervised"]:
            from codex_workers import supervise
            try:
                reason = supervise(action, run_guard, check_tool)
            except (KeyError, OSError, TypeError, ValueError) as error:
                raise IdentityError("Worker authorization or identity unavailable") from error
            if reason or action["hook_event_name"] != "PostToolUse":
                return reason
        if action["hook_event_name"] == "UserPromptSubmit":
            prompt = action.get("prompt", "")
            if not prompt.lstrip().startswith("<codex_delegation>"):
                run_guard("run", action)
        if action["hook_event_name"] != "PreToolUse":
            from codex_events import reminders
            return reminders(HOOKS, action)
        reason = check_tool(action)
        if reason:
            return reason
        if action["tool_name"] == "Bash":
            return checkpoint(action)


def check_tool(action):
    shell = action["tool_name"] == "Bash"
    connector = action["tool_name"].startswith("mcp__")
    guards = ("docs", "comment")
    if shell:
        guards = ("zsh", "inline", "git", "outbound")
    elif connector:
        guards = ("outbound",)
    for name in ("stage", "run", *guards):
        reason = run_guard(name, action)
        if reason:
            return reason
    if connector and action["tool_name"] != "mcp__plugin_atlassian_atlassian__getJiraIssue":
        return "Unsupported connector"


def respond(reason, event, resume):
    if reason and event in ("SessionStart", "UserPromptSubmit", "PostToolUse"):
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": reason}}))
    elif reason:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": f"{reason} Stop and hand off to Claude for review. No approval granted.{resume}"
        }}))


def main():
    event = "PreToolUse"
    data = {}
    try:
        payload = json.load(sys.stdin)
        data = dict(payload, _resume="")
        event = data["hook_event_name"]
        actions = normalize(data)
        reason = evaluate(actions)
    except IdentityError as error:
        reason = f"Jig guard unavailable ({error}). Unattended automation blocked. Contact Claude."
    except Exception as error:
        reason = f"Jig guard unavailable ({type(error).__name__}). Unattended automation blocked. Contact Claude."
    respond(reason, event, data.get("_resume", ""))


if __name__ == "__main__":
    if sys.argv[1:2] == ["gate"] and len(sys.argv) == 3:
        print(gate(sys.argv[2]))
    else:
        main()
