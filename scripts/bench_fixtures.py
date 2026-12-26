"""bench.py's inputs: seeded run states, hook events and the disposable repository that holds them.

Imported by bench.py, whose `fixtures` command rewrites tests/fixtures/bench from the seed; not run on its own.
"""
import json
import os
import random
import shutil
import subprocess

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(CORE, "tests", "fixtures", "bench")
SEED = 72
SPECS = {"bench10": 10, "bench1000": 1000, "benchdone": 3, "benchreviewed": 3}
GENERATED = ("bench1000",)
STAGE_A_OVER = ("benchdone", "benchreviewed")
TICKET = "bench"
SESSION = "bench-session"
STEPS = ["explore", "tickets", "review", "e2e", "grade", "pr", "cleanup", "retro"]
TOUCHES = ["src/model", "src/model/field.py", "src/page", "src/form", "src/form/field.py", "docs/a.md", "tests",
           "README.md", "scripts"]
SETTINGS = {"version": 1, "committed": True, "tracker": {"kind": "github", "tickets": "gh issue view"},
            "checks": "true", "docs": {"glossary": "GLOSSARY.md", "adr": "docs/adr"},
            "runData": ".claude/workflow-runs", "verifySkill": "verify-demo", "implementers": 6}
EVENTS = {"ls": "ls", "stage": "python3 ~/.claude/skills/implement/scripts/stage.py stay 72",
          "commit": "git commit -m bench", "push": "git push origin main",
          "publish": "publish release"}
RUN_EVENTS = {"edit": {"hook_event_name": "PreToolUse", "tool_name": "Write",
                       "tool_input": {"file_path": "@REPO@/a.py"}},
              "prompt": {"hook_event_name": "UserPromptSubmit", "prompt": "carry on"},
              "comment": {"hook_event_name": "PreToolUse", "tool_name": "Write",
                          "tool_input": {"file_path": "@REPO@/a.py", "content": "# bench\n"}}}


COMMITTER = {f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER")
             for what, value in (("NAME", "b"), ("EMAIL", "b@b"), ("DATE", "2026-01-01T00:00:00Z"))}


def dumps(value):
    return json.dumps(value, indent=1) + "\n"


def gen_spec(name, size, seed=SEED):
    """A synthetic run state of `size` tickets: a merged prefix, a few in flight, one blocked, the rest pending."""
    rng = random.Random(f"{seed}-{name}")
    tickets = {}
    for n in range(1, size + 1):
        tid = str(n)
        blockers = rng.sample(range(1, n), min(rng.choice([0, 0, 1, 2]), n - 1)) if n > 1 else []
        tickets[tid] = {"title": f"Ticket {tid}", "blockedBy": [str(b) for b in sorted(blockers)],
                        "touches": rng.sample(TOUCHES, rng.choice([0, 1, 1, 2])), "status": "pending", "agents": [],
                        "fixes": 0, "branch": None, "worktree": None, "baseCommit": None, "merged": None,
                        "report": None}
    ids = list(tickets)
    if name in STAGE_A_OVER:
        for t in tickets.values():
            t.update(status="merged", merged="a" * 40)
    else:
        for tid in ids[:max(1, size // 5)]:
            tickets[tid].update(status="merged", merged="a" * 40)
        later = ids[max(1, size // 5):]
        for status, tid in zip(("running", "pass", "issues", "conflict", "blocked"), later[:5]):
            tickets[tid].update(status=status)
            if status != "blocked":
                tickets[tid].update(branch=f"bench/t{tid}", worktree=f"/work/t{tid}", fixes=1)
        tickets[later[4]]["blockedWhy"] = "needs a decision"
    steps = {k: {"state": "pending"} for k in STEPS}
    if name in STAGE_A_OVER:
        steps["explore"] = {"state": "skipped", "reason": "small change"}
        steps["tickets"] = {"state": "done"}
    if name == "benchreviewed":
        steps["review"] = {"state": "done"}
    return {"spec": name, "base": "main", "baseCommit": "0" * 40, "branch": "bench/integration",
            "worktree": "/work/integration", "tickets": tickets, "work": [], "steps": steps, "sessions": [],
            "firstMerge": None, "notes": [{"kind": "pr", "text": "draft pr 1"}, {"kind": "open", "text": "one open item"}],
            "passedTrees": [], "bootstrap": None}


def state_text(name):
    return dumps(gen_spec(name, SPECS[name]))


def event(command, cwd="@REPO@"):
    return {"session_id": SESSION, "cwd": cwd, "tool_name": "Bash", "tool_input": {"command": command}}


def write_fixtures(dest=FIXTURES):
    os.makedirs(dest, exist_ok=True)
    files = {"workflow.json": dumps(SETTINGS),
             "grades.md": "# Grades\n\n**Current autonomy level: 2.**\n",
             "implement-active.json": dumps({"sessions": [SESSION], "ended_sessions": [], "phase": "build"}),
             "implement-over.json": dumps({"sessions": [SESSION], "ended_sessions": [SESSION], "phase": "verify"})}
    for name, command in EVENTS.items():
        files[f"event-{name}.json"] = dumps(event(command))
    for name, given in RUN_EVENTS.items():
        files[f"event-{name}.json"] = dumps(dict(given, session_id=SESSION, cwd="@REPO@"))
    files.update({f"state-{name}.json": state_text(name) for name in SPECS if name not in GENERATED})
    for name, text in files.items():
        with open(os.path.join(dest, name), "w") as f:
            f.write(text)


def setup_repo(root, implement="active", fixtures=FIXTURES):
    """A disposable repository holding the fixtures; safe to call again on the same root."""
    shutil.rmtree(root, ignore_errors=True)
    runs = os.path.join(root, ".claude", "workflow-runs", "runs")
    os.makedirs(runs)
    subprocess.run(["git", "init", "-q", "-b", "main", root], check=True)
    copies = {"workflow.json": os.path.join(root, ".claude", "workflow.json"),
              "grades.md": os.path.join(root, ".claude", "workflow-runs", "grades.md"),
              f"implement-{implement}.json": os.path.join(runs, f"{TICKET}-implement.json")}
    states = {name: os.path.join(runs, f"{name}-state.json") for name in SPECS}
    copies.update({f"state-{name}.json": path for name, path in states.items() if name not in GENERATED})
    for name, dest in copies.items():
        with open(os.path.join(fixtures, name), "rb") as src, open(dest, "wb") as out:
            out.write(src.read())
    for name in GENERATED:
        with open(states[name], "w") as out:
            out.write(state_text(name))


def prepare_claim(root, spec, ticket):
    """Leave <ticket> to be claimed: pending, with an integration branch to cut from and no worktree of its own."""
    shutil.rmtree(root + "-worktrees", ignore_errors=True)
    path = os.path.join(root, ".claude", "workflow-runs", "runs", f"{spec}-state.json")
    with open(path) as f:
        state = json.load(f)
    state["tickets"][ticket].update(status="pending", merged=None)
    with open(path, "w") as f:
        json.dump(state, f, indent=2)
    for args in (["commit", "-q", "--allow-empty", "-m", "base"], ["branch", state["branch"]]):
        subprocess.run(["git", "-C", root, *args], check=True, env=dict(os.environ, **COMMITTER))


def event_text(name, root):
    with open(os.path.join(FIXTURES, f"event-{name}.json")) as f:
        return f.read().replace("@REPO@", root)
