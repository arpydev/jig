#!/usr/bin/env python3
"""Read and check a repository's workflow settings (.jig/workflow.json or .claude/workflow.json).

Usage (run from anywhere inside the repository, or pass --repo):
  settings.py path                 print the settings file's path (always in the main checkout)
  settings.py get <dotted.key>     print one value; exit 1 if it is missing
  settings.py set <dotted.key> <value>
                                   save a text value, keeping every other setting; refuse it
                                   when the result fails check
  settings.py check                check the file against the format; exit 1 on any problem
  settings.py exclude              hide the settings and verify skill with .git/info/exclude
                                   (only when "committed" is false; safe to rerun)
  settings.py never-commit         print the paths the core must never stage
  settings.py link                 link the projectSkills into .claude/skills (safe to rerun)
  settings.py steps <step> [--paths]
                                   print the step's additions, one per line: a file's absolute path
                                   or skill:<name>; prints nothing when there are no settings.
                                   --paths prints each skill as its SKILL.md path instead, for an
                                   agent with no Skill tool to read
  settings.py model <role>         print the role's model (session, sonnet, opus or haiku): the
                                   project's override, or the core default; works without settings

Every command stops when both files exist and differ, and shows each difference (hooks/resolve.py).
The format is in ../references/settings.md.
"""
import glob
import json
import os
import re
import shutil
import sys

STEPS = ["grill", "domain", "design", "spec", "tickets", "plan", "build", "deploy", "verify", "review", "retro"]
TRACKERS = {"github": [], "gitlab": [], "local": ["dir"], "jira": ["site", "keyPattern"], "other": []}
MODELS = ("session", "sonnet", "opus", "haiku")
ROLES = {
    "implementer": "session",
    "explorer": "sonnet",
    "merger": "sonnet",
    "standardsReviewer": "sonnet",
    "specReviewer": "sonnet",
    "correctnessReviewer": "opus",
}
REQUIRED = ["version", "committed", "tracker", "checks", "docs", "runData", "verifySkill"]
RATCHET = os.path.join(os.path.dirname(os.path.realpath(__file__)), "ratchet.py")
CORE = os.path.normpath(os.path.join(RATCHET, "../../../.."))
GUIDE = os.path.join(CORE, "docs", "guide.md")
sys.path.append(os.path.join(CORE, "hooks"))
import resolve  # noqa: E402


def fail(msg, code=1):
    print(msg, file=sys.stderr)
    sys.exit(code)


def node_command():
    """node from PATH, else the newest nvm install, which shells that never loaded nvm (hooks, agents) lack."""
    found = shutil.which("node")
    if found:
        return found
    installs = glob.glob(os.path.expanduser("~/.nvm/versions/node/*/bin/node"))
    return max(installs, key=lambda p: [int(n) for n in re.findall(r"\d+", p)], default="node")


def main_checkout(repo):
    root = resolve.main_checkout(repo) if os.path.isdir(repo) else None
    if not root:
        fail(f"not a git repository: {repo}")
    return root


def settings_path(root):
    """The settings file in use, or None; stops when the project's two files differ."""
    try:
        return resolve.settings_file(root)
    except resolve.Conflict as e:
        fail(str(e))


def load(root):
    path = settings_path(root)
    if not path:
        fail(f"no settings at {os.path.join(root, resolve.LEGACY)}; run the setup-workflow skill (see {GUIDE}#set-up-a-repository)")
    with open(path) as f:
        try:
            return json.load(f)
        except json.JSONDecodeError as e:
            fail(f"{path} is not valid JSON: {e} (see {GUIDE}#set-up-a-repository)")


def expand(root, p):
    p = os.path.expanduser(p)
    return p if os.path.isabs(p) else os.path.join(root, p)


def skill_dirs(root):
    return (os.path.join(root, ".claude", "skills"), os.path.join(resolve.claude_home(), "skills"))


def skill_exists(root, name):
    return any(os.path.isdir(os.path.join(d, name)) for d in skill_dirs(root))


def skill_path(root, name):
    """The SKILL.md a skill name resolves to: the project's copy first, as Claude Code loads it."""
    for d in skill_dirs(root):
        p = os.path.join(d, name, "SKILL.md")
        if os.path.isfile(p):
            return os.path.realpath(p)
    fail(f"skill not installed: {name}")


def agent_exists(root, name):
    return any(os.path.isfile(os.path.join(d, name + ".md")) for d in (os.path.join(resolve.claude_home(), "agents"), os.path.join(root, ".claude", "agents")))


def pack_checks_problems(s):
    names = s.get("packChecks", [])
    if isinstance(names, list) and all(isinstance(n, str) and n.strip() for n in names):
        return []
    return ['packChecks must be a list of check names, such as ["changelog"]']


def worktree_problems(s):
    meaning = {"worktreeSetup": "the command run in each new worktree",
               "worktreeFolder": "the folder that holds the worktrees of runs"}
    out = [f"{key} must be {what}" for key, what in meaning.items()
           if key in s and not (isinstance(s[key], str) and s[key].strip())]
    return out + [f"{key}: write another user's home as a full path, not ~name" for key in ("runData", "worktreeFolder")
                  if re.match("~[^/]", str(s.get(key, "")))]


def problems(root, s):
    out = [f"missing key: {k}" for k in REQUIRED if k not in s]
    if out:
        return out
    if s["version"] != 1:
        out.append(f"unknown version: {s['version']}")
    if not isinstance(s["committed"], bool):
        out.append("committed must be true or false")
    kind = s["tracker"].get("kind")
    if kind not in TRACKERS:
        out.append(f"tracker.kind must be one of {', '.join(TRACKERS)}")
    else:
        out += [f"tracker.{k} is required for {kind}" for k in TRACKERS[kind] if not s["tracker"].get(k)]
    if not isinstance(s["checks"], str) or not s["checks"].strip():
        out.append("checks must be the command that runs the project's checks")
    if "tickets" in s["tracker"] and not (isinstance(s["tracker"]["tickets"], str) and s["tracker"]["tickets"].strip()):
        out.append("tracker.tickets must say how to fetch one ticket, or a spec's tickets with their blockers: a command or an instruction")
    n = s.get("implementers", 1)
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        out.append("implementers must be a whole number of 1 or more")
    if "signedOff" in s and not (isinstance(s["signedOff"], str) and s["signedOff"].strip()):
        out.append("signedOff must be the command that exits 0 once a run's ticket is signed off; it gets the run key")
    if "workerAgent" in s:
        name = s["workerAgent"]
        if not (isinstance(name, str) and name.strip()):
            out.append("workerAgent must be an agent's name")
        elif not agent_exists(root, name):
            out.append(f"workerAgent: agent not installed: {name}")
    if "ratchet" in s:
        copy = expand(root, s["ratchet"])
        if not os.path.isfile(copy):
            out.append(f"ratchet: file not found: {s['ratchet']}")
        else:
            with open(copy, "rb") as a, open(RATCHET, "rb") as b:
                if a.read() != b.read():
                    out.append(f"ratchet: {s['ratchet']} differs from the core's copy; "
                               f"run `ratchet.py install {root} --to {s['ratchet']}`")
    out += [f"docs.{k} is required" for k in ("glossary", "adr") if not s["docs"].get(k)]
    out += pack_checks_problems(s) + worktree_problems(s)
    for step, adds in s.get("steps", {}).items():
        if step not in STEPS:
            out.append(f"steps.{step}: unknown step (use one of {', '.join(STEPS)})")
            continue
        for a in adds:
            if a.startswith("skill:"):
                if not skill_exists(root, a[6:]):
                    out.append(f"steps.{step}: skill not installed: {a[6:]}")
            elif not os.path.exists(expand(root, a)):
                out.append(f"steps.{step}: file not found: {a}")
    for p in s.get("projectSkills", []):
        if not os.path.isfile(os.path.join(expand(root, p), "SKILL.md")):
            out.append(f"projectSkills: not a skill folder: {p}")
    ast = s.get("ast", {})
    if not isinstance(ast, dict) or not all(isinstance(t, str) and t.strip() for t in ast.values()):
        out.append("ast must map each language to its tool, such as {\"typescript\": \"node_modules/typescript\"}")
    for role, model in s.get("models", {}).items():
        if role not in ROLES:
            out.append(f"models.{role}: unknown role (use one of {', '.join(ROLES)})")
        if model not in MODELS:
            out.append(f"models.{role}: unknown model {model}")
    return out


def save(root, s, key, value):
    *parents, last = key.split(".")
    v = s
    for part in parents:
        v = v.setdefault(part, {})
        if not isinstance(v, dict):
            fail(f"{key}: {part} is not an object")
    v[last] = value
    out = problems(root, s)
    if out:
        fail(f"not saved: {key} {value} would leave these problems:\n" + "\n".join(out))
    for path in resolve.settings_files(root):
        with open(path, "w") as f:
            json.dump(s, f, indent=2)
            f.write("\n")
    print(f"saved {key}")


def never_commit(root, s):
    if s.get("committed"):
        return []
    skills = [s.get("verifySkill", "verify-*")] + [os.path.basename(os.path.normpath(p)) for p in s.get("projectSkills", [])]
    return [os.path.relpath(p, root) for p in resolve.settings_files(root)] + [os.path.join(".claude", "skills", n) for n in skills]


def link(root, s):
    bad = 0
    for p in s.get("projectSkills", []):
        src = os.path.normpath(expand(root, p))
        dest = os.path.join(root, ".claude", "skills", os.path.basename(src))
        if os.path.islink(dest) and os.path.realpath(dest) == os.path.realpath(src):
            print(f"ok        {dest}")
        elif os.path.lexists(dest):
            print(f"CONFLICT  {dest} exists and is not a link to {src}")
            bad += 1
        else:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            os.symlink(src, dest)
            print(f"linked    {dest} -> {src}")
    if bad:
        sys.exit(1)


def exclude(root, s):
    paths = never_commit(root, s)
    if not paths:
        print("committed is true; nothing to exclude")
        return
    ex = os.path.join(root, ".git", "info", "exclude")
    os.makedirs(os.path.dirname(ex), exist_ok=True)
    have = []
    if os.path.exists(ex):
        with open(ex) as f:
            have = f.read().splitlines()
    new = ["/" + p for p in paths if "/" + p not in have]
    if new:
        with open(ex, "a") as f:
            f.write("".join(line + "\n" for line in new))
    print(f"excluded: {', '.join(paths)}" + ("" if new else " (already)"))


def main(argv):
    repo = "."
    if "--repo" in argv:
        i = argv.index("--repo")
        repo = argv[i + 1]
        del argv[i:i + 2]
    if not argv:
        fail(__doc__)
    root = main_checkout(repo)
    cmd = argv[0]
    if cmd == "path":
        print(settings_path(root) or os.path.join(root, resolve.LEGACY))
        return
    if cmd == "steps":
        paths = "--paths" in argv
        argv = [a for a in argv if a != "--paths"]
        if len(argv) < 2 or argv[1] not in STEPS:
            fail(f"usage: settings.py steps <{'|'.join(STEPS)}>")
        if not settings_path(root):
            print("no workflow settings in this repository; no step additions", file=sys.stderr)
            return
        for a in load(root).get("steps", {}).get(argv[1], []):
            if a.startswith("skill:"):
                print(skill_path(root, a[6:]) if paths else a)
            else:
                print(expand(root, a))
        return
    if cmd == "model":
        if len(argv) < 2 or argv[1] not in ROLES:
            fail(f"usage: settings.py model <{'|'.join(ROLES)}>")
        print((load(root).get("models", {}) if settings_path(root) else {}).get(argv[1], ROLES[argv[1]]))
        return
    s = load(root)
    if cmd == "get":
        if len(argv) < 2:
            fail("usage: settings.py get <dotted.key>")
        v = s
        for part in argv[1].split("."):
            if not isinstance(v, dict) or part not in v:
                fail(f"not set: {argv[1]}")
            v = v[part]
        print(v if isinstance(v, str) else json.dumps(v))
    elif cmd == "set":
        if len(argv) < 3:
            fail("usage: settings.py set <dotted.key> <value>")
        save(root, s, argv[1], argv[2])
    elif cmd == "check":
        out = problems(root, s)
        for p in out:
            print(p)
        if out:
            fail(f"See {GUIDE}#set-up-a-repository")
        print("ok")
    elif cmd == "exclude":
        exclude(root, s)
    elif cmd == "link":
        link(root, s)
    elif cmd == "never-commit":
        print("\n".join(never_commit(root, s)))
    else:
        fail(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
