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
sys.path.insert(1, str(HOOKS))


class IdentityError(ValueError):
    pass


def registered_project():
    args = sys.argv[1:]
    if not args:
        return None, None
    if len(args) != 4 or args[0] != "--jig-project" or args[2] != "--revision":
        raise ValueError("Unknown registration")
    return args[1], args[3]


def check_registration(project, registered):
    from codex_events import Refused
    from codex_setup import check_packs, revision
    import resolve

    check_packs()
    if revision() != registered:
        raise Refused("Stale Jig registration. Run codex_setup.py update, then review /hooks.")
    if not resolve.settings_files(project):
        raise ValueError("Missing project settings")


def covers(project, path):
    import resolve

    if project:
        return resolve.main_checkout(path) == project
    return resolve.for_guard(path).root is not None


def run_data_folder(path):
    import resolve

    found = resolve.for_guard(path)
    folder = found.root and resolve.run_data(found.root, found.settings)
    return os.path.realpath(folder) if folder else None


def patched_from_outside(project, data):
    if data.get("tool_name") != "apply_patch":
        return False
    from codex_events import patch_targets

    run_data = None
    if project:
        with contextlib.suppress(OSError, ValueError, AttributeError):
            run_data = run_data_folder(project)
    return any(covers(project, target) or run_data and target.resolve().is_relative_to(run_data)
               for target in patch_targets(data))


def joined_runs(directory, session):
    runs = {}
    for path in (Path(directory) / "runs").glob("*-implement.json"):
        with path.open() as stream:
            state = json.load(stream)
        if not isinstance(state, dict):
            raise ValueError("Invalid stage")
        if session in state.get("sessions", []):
            runs[path.name.removesuffix("-implement.json")] = state
    return runs


def resume_note(runs):
    note = ""
    for ticket, state in runs.items():
        branch = state.get("owner", {}).get("branch") or ""
        phase = state.get("phase", "")
        if (re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", ticket)
                and re.fullmatch(r"[\w./-]+", branch) and re.fullmatch(r"[a-z]+", phase)):
            note = (f" Resume {ticket} ({phase}, branch {branch}) in the recorded worktree. "
                    f"When the developer hands it to Claude, run stage.py start {ticket} there, follow what it "
                    f"asks if the stage hasn't ended, and read {ticket}-handoff.md and {ticket}.md. "
                    f"Recheck the project gate.")
    return note


def check_controls(claude_home):
    installed = Path(claude_home) / "hooks/outbound-checks"
    bundled = HOOKS / "outbound-checks"
    default = installed if installed.exists() else bundled
    checks = Path(os.environ.setdefault("OUTBOUND_CHECKS_DIR", str(default)))
    if not checks.is_dir() or not (HOOKS / "override.py").is_file():
        raise ValueError("Missing Jig controls")
    if checks in (installed, bundled):
        for name in ("public-push", "knowledge", "brevity"):
            if not (checks / f"{name}.py").is_file():
                raise ValueError("Missing outbound check")


def tool_actions(data):
    from codex_events import Refused, edits, session_matches

    if "CODEX_THREAD_ID" in os.environ and data["session_id"] != os.environ["CODEX_THREAD_ID"]:
        raise IdentityError("Thread identity mismatch")
    if not session_matches(data):
        raise IdentityError("Unconfirmed session transcript")
    if data["hook_event_name"] in ("UserPromptSubmit", "PostToolUse", "SessionStart"):
        return [data]
    if data["hook_event_name"] == "PreToolUse" and data["tool_name"] == "apply_patch":
        return edits(data)
    if data["hook_event_name"] != "PreToolUse" or not isinstance(data["tool_input"], dict):
        raise ValueError("Invalid tool")
    if data["tool_name"] == "Bash" and set(data["tool_input"]) - {"command", "description"}:
        raise ValueError("Unmapped shell input")
    if data["tool_name"] != "Bash" and not data["tool_name"].startswith("mcp__plugin_atlassian_atlassian__"):
        raise Refused("Unsupported tool.")
    return [data]


def normalize(data):
    if not re.fullmatch(r"[\w.-]+", data["session_id"]) or not Path(data["cwd"]).is_absolute():
        raise ValueError("Invalid session or directory")
    os.chdir(data["cwd"])
    import resolve

    project, registered = registered_project()
    if not covers(project, data["cwd"]):
        if patched_from_outside(project, data):
            from codex_events import Refused
            raise Refused("Patch this project from its own folder.")
        return []
    from codex_workers import SPAWN, WAIT

    if project:
        check_registration(project, registered)
    data["_warnings"].extend(filter(None, [resolve.for_guard(data["cwd"]).warning]))
    directory = run_data_folder(data["cwd"])
    data["_directory"] = directory
    data["_runs"] = joined_runs(directory, data["session_id"]) if directory else {}
    data["_resume"] = resume_note(data["_runs"])
    check_controls(resolve.claude_home())
    data["_supervised"] = bool(data.get("agent_id") or data.get("agent_type") or data.get("tool_name") in (SPAWN, WAIT))
    return [data] if data["_supervised"] else tool_actions(data)


def ask_jig(name, data):
    """The run and stage rules live in `jig`. No answer raises, so the call is denied."""
    from codex_setup import jig
    import override

    judge = [] if data["hook_event_name"] == "UserPromptSubmit" else ["--judge"]
    command = [jig.program(), "--needs", jig.NEEDS, "guard", name, "--hook", HOOKS / "jig-guard.sh", *judge]
    result = subprocess.run(command, input=json.dumps(data), capture_output=True, text=True, timeout=10, check=True)
    said = json.loads(result.stdout or "{}")
    data["_warnings"].extend(filter(None, [said.get("warning") or said.get("systemMessage")]))
    if "reason" not in said or said["rule"] and override.lifted(data, f"{name}-guard", said["rule"]):
        return None
    return said["reason"] + said["note"]


def run_guard(name, data):
    if name in ("run", "stage"):
        return ask_jig(name, data)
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
        result = json.loads(output.getvalue()).get("hookSpecificOutput")
        if not result:
            return None
        if result["permissionDecision"] not in ("deny", "ask"):
            raise ValueError(name)
        reason = result["permissionDecisionReason"] or name
        if result["permissionDecision"] == "ask":
            reason = re.sub(r"Approve[^.]*\.", "", reason).strip()
        return reason


SKILLS = HOOKS.parent / "skills"
LEDGER = SKILLS / "grade-run/scripts/ledger.py"
STAGE = SKILLS / "implement/scripts/stage.py"
UNSUPPORTED = "Unsupported workflow transition"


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


def transition(action, operation, ticket, rest):
    identity = ["--session", action["session_id"]]
    if operation == "start":
        return None if rest == identity else UNSUPPORTED
    state = action["_runs"].get(ticket, {})
    owner = state.get("owner", {})
    if owner.get("host") != "codex" or owner.get("worktree") != os.path.realpath(action["cwd"]):
        return UNSUPPORTED
    if operation in ("criteria", "done") and len(rest) == 3 and rest[1:] == identity and not rest[0].startswith("--"):
        return None
    return UNSUPPORTED


def session_hint(command):
    match = re.search(r"stage\.py start ([A-Za-z0-9][\w.-]*)", command)
    if not match:
        return ""
    return f'. Use python3 {STAGE} start {match.group(1)} --session "$CODEX_THREAD_ID".'


def checkpoint(action):
    command = action["tool_input"]["command"]
    expanded = command.replace('"$CODEX_THREAD_ID"', action["session_id"])
    args = shlex.split(expanded) if re.fullmatch(r"[\w./' -]+", expanded) else []
    if (len(args) == 5 and args[:2] == ["python3", "-I"] and args[3] == "gate"
            and Path(args[2]).resolve() == Path(__file__).resolve()):
        return None
    if (len(args) >= 6 and args[0] == "python3" and Path(args[1]).resolve() == STAGE
            and re.fullmatch(r"[A-Za-z0-9][\w.-]*", args[3])):
        reason = transition(action, args[2], args[3], args[4:])
        return reason + session_hint(command) if reason == UNSUPPORTED else reason
    if not re.fullmatch(r"(pwd|git (status|diff|log)|(?:ls|cat|head|tail|rg)(?: [\w./][\w./-]*)*)", command):
        return "Unsupported shell command" + session_hint(command)


class Overrides:
    """Lend the developer's one-use overrides while a call is judged. Spend them only when it goes ahead."""

    def __init__(self):
        import override

        self.shared = override
        self.spend_one = override.lifted
        self.lent = {}
        override.lifted = self.lend

    def lend(self, data, guard, rule):
        if data.get("agent_id") or data.get("agent_type") or self.shared.PROTECTED & {guard, rule}:
            return False
        if guard not in self.lent:
            if not self.shared.pending(data["session_id"], guard):
                return False
            self.lent[guard] = (data, guard, rule)
        return True

    def spend(self):
        """False when a call sent at the same time took an override first. Each spend holds the marker's lock."""
        return all([self.spend_one(*use) for use in self.lent.values()])


def supervised(action):
    from codex_workers import supervise

    try:
        return supervise(action, run_guard, check_tool)
    except (KeyError, OSError, TypeError, ValueError) as error:
        raise IdentityError("Worker authorization or identity unavailable") from error


def judge(actions):
    from codex_events import reminders

    first = actions[0]
    event = first["hook_event_name"]
    if first["_supervised"]:
        reason = supervised(first)
        if reason or event != "PostToolUse" or first.get("agent_id"):
            return reason
    if event == "UserPromptSubmit" and not first.get("prompt", "").lstrip().startswith("<codex_delegation>"):
        run_guard("run", first)
    if event != "PreToolUse":
        return reminders(HOOKS, first)
    for action in actions:
        reason = check_tool(action)
        if reason:
            return reason
    if first["tool_name"] == "Bash":
        return checkpoint(first)


def evaluate(actions):
    if not actions:
        return None
    overrides = Overrides()
    reason = judge(actions)
    if not reason and not overrides.spend():
        return "Another call already used this override."
    return reason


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


WORKER_NEXT = "Only this call is denied; carry on with the rest of your task. No approval granted."


def respond(reason, data):
    event = data.get("hook_event_name", "PreToolUse")
    next_step = WORKER_NEXT
    if not data.get("agent_id"):
        next_step = f"Stop and hand off to Claude for review. No approval granted.{data.get('_resume', '')}"
    warnings = dict.fromkeys(line for warning in data.get("_warnings", []) for line in warning.split("\n"))
    out = {"systemMessage": "\n".join(warnings)} if warnings else {}
    if reason and event in ("SessionStart", "UserPromptSubmit", "PostToolUse"):
        out["hookSpecificOutput"] = {"hookEventName": event, "additionalContext": reason}
    elif reason:
        out["hookSpecificOutput"] = {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                     "permissionDecisionReason": f"{reason} {next_step}"}
    if out:
        print(json.dumps(out))


def main():
    data = {}
    try:
        payload = json.load(sys.stdin)
        data = dict(payload, _resume="", _warnings=[])
        actions = normalize(data)
        reason = evaluate(actions)
    except IdentityError as error:
        reason = f"Jig guard unavailable ({error}). Unattended automation blocked. Contact Claude."
    except Exception as error:
        reason = getattr(error, "shown", None) or f"Jig guard unavailable ({type(error).__name__}). Unattended automation blocked. Contact Claude."
    respond(reason, data)


if __name__ == "__main__":
    if sys.argv[1:2] == ["gate"] and len(sys.argv) == 3:
        print(gate(sys.argv[2]))
    else:
        main()
