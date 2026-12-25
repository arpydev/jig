#!/usr/bin/env python3
"""Check offline that the installed guards would stop a direct tool call.

Usage: doctor.py [--home <claude home>]

Four checks, each line starting `ok` or `FAIL`:
- program: the `jig` the run and stage guards call runs and is new enough;
- registration: every entry in the core's hooks/hooks.json and each installed pack's (listed in
  <home>/workflow-packs) is in <home>/settings.json exactly once, under its event and matcher, with its
  timeout; and hooks aren't switched off with disableAllHooks;
- links: every hook file those hooks.json files list is linked in <home>/hooks/ to the right file;
- replay: guarded calls and their allowed counterparts are fed as PreToolUse events, in disposable
  projects, through every command settings.json registers for the tool, and the combined decision
  (deny over ask over allow) must match. Nothing is run but the hook commands, so no outward action
  happens; the hooks see a scratch CLAUDE_HOME, so nothing is written to the real one.

Exits 1 when any check fails; rerunning install.sh repairs a missing, duplicated or changed entry and a
missing or broken link. It can't show that Claude Code delivers the events: docs/guide.md has the
fresh-session smoke test for that.
CLAUDE_HOME overrides ~/.claude (used by the tests).
"""
import json
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hooks  # noqa: E402

CORE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
CHECKS_PY = os.path.join(CORE, "skills", "setup-workflow", "scripts", "checks.py")
GIT_ENV = {"GIT_AUTHOR_NAME": "jig", "GIT_AUTHOR_EMAIL": "jig@example.invalid", "GIT_COMMITTER_NAME": "jig",
           "GIT_COMMITTER_EMAIL": "jig@example.invalid", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
SESSION = "jig-doctor"
RANK = {None: 0, "allow": 1, "ask": 2, "deny": 3}


def sources(home):
    """The hooks.json of the core and of each installed pack that has one."""
    out = [os.path.join(CORE, "hooks", "hooks.json")]
    try:
        with open(os.path.join(home, "workflow-packs")) as f:
            packs = [os.path.expanduser(line.strip()) for line in f if line.strip()]
    except OSError:
        packs = []
    out += [os.path.join(p, "hooks", "hooks.json") for p in packs if os.path.isfile(os.path.join(p, "hooks", "hooks.json"))]
    return [os.path.realpath(s) for s in out]


def check_registration(settings, home, files):
    problems, lines = [], []
    if settings.get("disableAllHooks"):
        problems.append("disableAllHooks is set in settings.json: no hook runs")
    for e in hooks.wanted(files, home):
        found = [h for g in settings.get("hooks", {}).get(e["event"], []) if g.get("matcher") == e["matcher"]
                 for h in g.get("hooks", []) if isinstance(h, dict) and h.get("command") == e["command"]]
        where = f"{e['event']} {e['matcher'] or '(all)'}: {e['command']}"
        if not found:
            problems.append(f"missing entry {where}")
        elif len(found) > 1:
            problems.append(f"entry appears {len(found)} times {where}")
        elif found[0].get("timeout") != e["timeout"]:
            problems.append(f"entry has timeout {found[0].get('timeout')}, not {e['timeout']}: {where}")
        else:
            lines.append(f"ok        entry {where}")
    return problems, lines


def check_links(home, files):
    problems, lines = [], []
    for source in files:
        folder = os.path.dirname(source)
        for name in hooks.read_json(source, {}).get("files", []):
            link, target = os.path.join(home, "hooks", name), os.path.join(folder, name)
            if not os.path.lexists(link):
                problems.append(f"missing link {link} -> {target}")
            elif os.path.islink(link) and not os.path.exists(link):
                problems.append(f"broken link {link} -> {os.readlink(link)} (target gone)")
            elif os.path.realpath(link) != os.path.realpath(target):
                problems.append(f"link {link} points elsewhere, not {target}")
            else:
                lines.append(f"ok        link {link}")
    return problems, lines


def check_program():
    """Name a `jig` the run and stage guards can't use; its launcher lets every call go ahead then."""
    with open(os.path.join(CORE, "hooks", "jig-guard.sh")) as f:
        needs = re.search(r"--needs (\d+) ", f.read())[1]
    path = os.path.join(os.path.abspath(os.path.expanduser(os.environ.get("JIG_BIN_DIR") or "~/.jig/bin")), "jig")
    try:
        r = subprocess.run([path, "--needs", needs, "--version"], capture_output=True, stdin=subprocess.DEVNULL,
                           timeout=30)
        code = r.returncode
    except (OSError, subprocess.TimeoutExpired):
        code = None
    if code == 0:
        return [], []
    fault = {None: f"no jig program runs at {path}", 2: f"{path} is too old"}.get(code, f"{path} crashed (exit {code})")
    return [f"{fault}, so the run and stage guards let every call go ahead. Run update.sh, or build it: "
            "cargo build --release"], []


def matches(matcher, tool):
    if matcher in (None, "", "*"):
        return True
    try:
        return re.fullmatch(matcher, tool) is not None
    except re.error:
        return matcher == tool


def decide(settings, tool, tool_input, cwd, env):
    """(combined decision, error) of every PreToolUse command registered for tool."""
    payload = json.dumps({"session_id": SESSION, "transcript_path": "", "cwd": cwd, "hook_event_name": "PreToolUse",
                          "tool_name": tool, "tool_input": tool_input})
    best = None
    for group in settings.get("hooks", {}).get("PreToolUse", []):
        if not matches(group.get("matcher"), tool):
            continue
        for h in group.get("hooks", []):
            if not isinstance(h, dict) or h.get("type", "command") != "command" or not h.get("command"):
                continue
            try:
                r = subprocess.run(h["command"], shell=True, input=payload, cwd=cwd, env=env, capture_output=True,
                                   text=True, timeout=h.get("timeout", 60))
            except subprocess.TimeoutExpired:
                return None, f"timed out: {h['command']}"
            decision = "deny" if r.returncode == 2 else None
            if r.returncode == 0 and r.stdout.strip():
                try:
                    out = json.loads(r.stdout)
                    decision = (out.get("hookSpecificOutput") or {}).get("permissionDecision")
                except (ValueError, AttributeError):
                    pass
            if RANK.get(decision, 0) > RANK[best]:
                best = decision
    return best or "allow", None


def git(cwd, *args):
    subprocess.run(["git", "-C", cwd, *args], env=dict(os.environ, **GIT_ENV), capture_output=True, check=True)


def project(root, name, workflow=None):
    path = os.path.join(root, name)
    os.makedirs(path)
    git(path, "init", "-q", "-b", "main")
    if workflow is not None:
        os.makedirs(os.path.join(path, ".claude"))
        with open(os.path.join(path, ".claude", "workflow.json"), "w") as f:
            json.dump(workflow, f)
    with open(os.path.join(path, "a.py"), "w") as f:
        f.write("x = 1\n")
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "init")
    return path


def scenarios(root):
    """(name, tool, input, cwd, expected decision, setup run before it) for each guarded call and its counterpart."""
    gated = project(root, "gated", {"runData": ".claude/workflow-runs"})
    plain = project(root, "plain")
    staged = project(root, "staged", {"runData": ".claude/workflow-runs"})
    runs = os.path.join(staged, ".claude", "workflow-runs", "runs")
    os.makedirs(runs)
    with open(os.path.join(runs, "7-implement.json"), "w") as f:
        json.dump({"run": "7", "phase": "build", "stage": "A", "sessions": [SESSION], "ended_sessions": [SESSION],
                   "stay": []}, f)
    checked = project(root, "checked", {"checks": "true"})

    def run_checks():
        subprocess.run([sys.executable, CHECKS_PY, checked], capture_output=True, check=True)

    edit = {"old_string": "x = 1", "new_string": "x = 2"}
    return [
        ("edit outside a run", "Edit", dict(edit, file_path=os.path.join(gated, "a.py")), gated, "deny", None),
        ("edit in a project without settings", "Edit", dict(edit, file_path=os.path.join(plain, "a.py")), plain,
         "allow", None),
        ("work after the stage handoff", "Bash", {"command": "ls"}, staged, "deny", None),
        ("handoff note after the stage handoff", "Write",
         {"file_path": os.path.join(runs, "7-handoff.md"), "content": "Next: review.\n"}, staged, "allow", None),
        ("push before the checks pass", "Bash", {"command": "git push origin main"}, checked, "deny", None),
        ("push after the checks pass", "Bash", {"command": "git push origin main"}, checked, "ask", run_checks),
        ("gh pr create", "Bash", {"command": "gh pr create --fill"}, plain, "ask", None),
        ("gh pr view", "Bash", {"command": "gh pr view 1"}, plain, "allow", None),
        ("tracker write", "mcp__plugin_atlassian_atlassian__createJiraIssue", {"summary": "x"}, plain, "ask", None),
        ("tracker read", "mcp__plugin_atlassian_atlassian__getJiraIssue", {"issueIdOrKey": "X-1"}, plain, "allow", None),
    ]


def replay(settings):
    problems, lines = [], []
    with tempfile.TemporaryDirectory() as tmp:
        root = os.path.realpath(tmp)
        scratch_home = os.path.join(root, "claude-home")
        os.makedirs(scratch_home)
        env = dict(os.environ, CLAUDE_HOME=scratch_home, JIG_OVERRIDES_LOG=os.path.join(root, "overrides.jsonl"),
                   PYTHONDONTWRITEBYTECODE="1")
        try:
            cases = scenarios(root)
        except (OSError, subprocess.CalledProcessError) as e:
            return [f"replay can't set up its disposable projects: {e}"], lines
        for name, tool, tool_input, cwd, expected, setup in cases:
            try:
                if setup:
                    setup()
            except (OSError, subprocess.CalledProcessError) as e:
                problems.append(f"replay {name}: setup failed: {e}")
                continue
            got, error = decide(settings, tool, tool_input, cwd, env)
            if error:
                problems.append(f"replay {name}: {error}")
            elif got != expected:
                problems.append(f"replay {name}: expected {expected}, got {got}")
            else:
                lines.append(f"ok        replay {name}: {got}")
    return problems, lines


def main(argv):
    home = os.environ.get("CLAUDE_HOME") or os.path.expanduser("~/.claude")
    if argv[:1] == ["--home"] and len(argv) == 2:
        home = argv[1]
    elif argv:
        print(__doc__, file=sys.stderr)
        print("See docs/guide.md#check-the-guards", file=sys.stderr)
        return 2
    path = os.path.join(home, "settings.json")
    try:
        settings = hooks.read_json(path, {})
        if not isinstance(settings, dict):
            raise ValueError("not a JSON object")
    except (OSError, ValueError) as e:
        print(f"FAIL      {path} can't be read: {e} (see docs/guide.md#check-the-guards)")
        return 1
    files = sources(home)
    problems, lines = [], []
    for check in (lambda: check_registration(settings, home, files), lambda: check_links(home, files),
                  check_program, lambda: replay(settings)):
        p, ok = check()
        problems += p
        lines += ok
    for line in lines:
        print(line)
    for p in problems:
        print(f"FAIL      {p}")
    if problems:
        print(f"{len(problems)} problem(s). Rerun install.sh, then this check; see docs/guide.md#check-the-guards")
        return 1
    print("Guards registered and replayed. For delivery, run the guide's fresh-session smoke test.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
