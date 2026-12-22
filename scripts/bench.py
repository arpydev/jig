#!/usr/bin/env python3
"""Benchmark the Rust driver against today's Python paths and a streamlined one-process Python path.

  bench.py fixtures              rewrite tests/fixtures/bench from the seed
  bench.py --check               check that the paths agree on the same inputs; time nothing
  bench.py [--samples N] [--cold N] [--out DIR]
                                 check first, then time every path; print a table, and with --out
                                 write bench.md and bench.json there

Paths: python-current (drive.py, stage-guard.py as installed), python-streamlined (scripts/bench_py.py,
one process, reads only) and rust (target/release/jig: status and hidden bench-* commands). It refuses to time
a path whose output differs from today's. Cold = caches cleared (Python __pycache__, a fresh copy of
the binary); warm = after three discarded runs. Limits: WSL2 or a laptop is noisy, and the page cache
is not dropped. There is no timing gate.
"""
import argparse
import hashlib
import json
import os
import platform
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(CORE, "tests", "fixtures", "bench")
DRIVE = os.path.join(CORE, "skills", "implement-spec", "scripts", "drive.py")
STAGE_GUARD = os.path.join(CORE, "hooks", "stage-guard.py")
BENCH_PY = os.path.join(CORE, "scripts", "bench_py.py")
HOOKS_JSON = os.path.join(CORE, "hooks", "hooks.json")
BINARY = os.path.join(CORE, "target", "release", "jig")
SEED = 72
SPECS = {"bench10": 10, "bench1000": 1000, "benchdone": 3, "benchreviewed": 3}
STAGE_A_OVER = ("benchdone", "benchreviewed")
TICKET = "bench"
SESSION = "bench-session"
STEPS = ["explore", "tickets", "review", "e2e", "grade", "pr", "cleanup", "retro"]
TOUCHES = ["src/model", "src/model/field.py", "src/page", "src/form", "src/form/field.py", "docs/a.md", "tests",
           "README.md", "scripts"]
SETTINGS = {"version": 1, "committed": True, "tracker": {"kind": "github", "tickets": "gh issue view"},
            "checks": "true", "docs": {"glossary": "GLOSSARY.md", "adr": "docs/adr"},
            "runData": ".claude/workflow-runs", "verifySkill": "verify-demo", "implementers": 6}
EVENTS = {"ls": "ls", "stage": "python3 ~/.claude/skills/implement/scripts/stage.py check 72"}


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
    for name, size in SPECS.items():
        files[f"state-{name}.json"] = dumps(gen_spec(name, size))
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
    copies.update({f"state-{name}.json": os.path.join(runs, f"{name}-state.json") for name in SPECS})
    for name, dest in copies.items():
        with open(os.path.join(fixtures, name), "rb") as src, open(dest, "wb") as out:
            out.write(src.read())


def event_text(name, root):
    with open(os.path.join(FIXTURES, f"event-{name}.json")) as f:
        return f.read().replace("@REPO@", root)


def base_env(home):
    env = {k: v for k, v in os.environ.items() if k not in ("JIG_SESSION_ID", "CLAUDE_CODE_SESSION_ID")}
    env["CLAUDE_HOME"] = home
    return env


def snapshot(root, home):
    """Every file under the repository (outside .git) and the Claude home, by path, content hash and
    modification time, so a rewrite with the same bytes still counts as a write."""
    found = {}
    for label, top in (("repo", root), ("home", home)):
        for folder, dirs, names in os.walk(top):
            dirs[:] = [d for d in dirs if d != ".git" and d != "__pycache__"]
            for name in names:
                path = os.path.join(folder, name)
                with open(path, "rb") as f:
                    digest = hashlib.sha1(f.read()).hexdigest()
                found[f"{label}:{os.path.relpath(path, top)}"] = (digest, os.stat(path).st_mtime_ns)
    return found


def changed(before, after):
    return sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))


CASES = [{"name": f"{kind} {spec}", "kind": kind, "spec": spec, "implement": "active"}
         for kind in ("status", "next") for spec in SPECS]
CASES += [{"name": "pre-tool ls (run active)", "kind": "pre-tool", "event": "ls", "implement": "active"},
          {"name": "pre-tool ls (stage over)", "kind": "pre-tool", "event": "ls", "implement": "over",
           "compare": "decision"},
          {"name": "pre-tool stage.py (stage over)", "kind": "pre-tool", "event": "stage", "implement": "over"}]
REFERENCE = "python-current"
DEFECTS = {"next benchreviewed": ("drive.py next names review in the stage B brief even once review is done",
                                  "at review (step 7: review-change, triage and fixes)",
                                  "at e2e (step 7: the full end-to-end suite on the integration branch)")}
OVERRIDE_NOTE = " If this rule is wrong here,"
WARMUP = 3
LAUNCH_TIMEOUT = 60
LIMITS = ["WSL2 or a laptop is noisy: compare medians, not single runs.",
          "The page cache is not dropped, so cold means no bytecode cache or a fresh binary copy, not a cold disk.",
          "Peak RSS is the largest single process in the path, from a separate GNU time run; blank without GNU time.",
          "Process counts come from a separate strace run, never from a timed one."]


def python_current(case):
    if case["kind"] == "pre-tool":
        return [[sys.executable, STAGE_GUARD]]
    return [[sys.executable, DRIVE, case["kind"], case["spec"]]]


def python_streamlined(case):
    if case["kind"] == "pre-tool":
        return [[sys.executable, BENCH_PY, "pre-tool"]]
    return [[sys.executable, BENCH_PY, case["kind"], case["spec"]]]


def rust(case):
    if not os.path.exists(BINARY):
        return None
    return [[BINARY, f"bench-{case['kind']}".replace("bench-status", "status")] + ([case["spec"]] if case["kind"] != "pre-tool" else [])]


def python_chain(case):
    """Every PreToolUse hook hooks.json runs on a Bash call, in order: today's full cost of one Bash call."""
    if case["kind"] != "pre-tool":
        return None
    with open(HOOKS_JSON) as f:
        entries = json.load(f)["entries"]
    hooks = os.path.join(CORE, "hooks")
    return [[a.replace("{hooks}", hooks) for a in shlex.split(e["command"])] for e in entries
            if e["event"] == "PreToolUse" and re.fullmatch(e.get("matcher") or ".*", "Bash")]


PATHS = {"python-current": python_current, "python-streamlined": python_streamlined, "rust": rust}
BASELINES = {"python-chain": python_chain}


def case_input(case, root):
    return event_text(case["event"], root) if case["kind"] == "pre-tool" else None


def case_env(home):
    return dict(base_env(home), CLAUDE_CODE_SESSION_ID=SESSION)


def count_children(trace):
    """Successful execve calls in an strace log: the entry process and every program it started."""
    with open(trace) as f:
        return sum(1 for line in f if "execve(" in line and re.search(r"= 0$", line.rstrip()))


def gnu_time():
    """GNU time's path, or None. It forks the path from its own small process, so the peak it reports is the
    path's: wait4 on a child of this harness would report the harness's memory, which the child inherits."""
    found = shutil.which("time")
    if not found:
        return None
    probe = subprocess.run([found, "--version"], capture_output=True, text=True)
    return found if "GNU" in probe.stdout + probe.stderr else None


def peak_kb(rss_file):
    with open(rss_file) as f:
        return int(f.read().split()[-1])


def launch(argvs, cwd, env, stdin=None, trace_dir=None, rss_dir=None):
    """Run each argv in turn on the same stdin; total wall time, last stdout and exit code. With trace_dir, the
    process count; with rss_dir, the largest peak RSS of any argv (None without GNU time)."""
    result = {"stdout": "", "code": 0, "ns": 0, "rss_kb": None, "processes": None}
    timer = gnu_time() if rss_dir else None
    traced = 0
    for i, argv in enumerate(argvs):
        trace = os.path.join(trace_dir, f"trace-{i}") if trace_dir else None
        if trace:
            argv = ["strace", "-f", "-qq", "-e", "trace=execve", "-o", trace] + argv
        rss_file = os.path.join(rss_dir, f"rss-{i}") if timer else None
        if rss_file:
            argv = [timer, "-f", "%M", "-o", rss_file] + argv
        with tempfile.TemporaryFile("w+") as out:
            start = time.perf_counter_ns()
            p = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=out,
                                 stderr=subprocess.DEVNULL, text=True)
            p.stdin.write(stdin or "")
            p.stdin.close()
            try:
                p.wait(timeout=LAUNCH_TIMEOUT)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
                raise RuntimeError(f"{shlex.join(argv)} ran over {LAUNCH_TIMEOUT} s") from None
            result["ns"] += time.perf_counter_ns() - start
            out.seek(0)
            result["stdout"] = out.read()
        result["code"] = p.returncode
        if rss_file:
            result["rss_kb"] = max(result["rss_kb"] or 0, peak_kb(rss_file))
        if trace:
            traced += count_children(trace)
    if trace_dir:
        result["processes"] = traced
    return result


def same_decision(a, b):
    """The deny case: same decision and the same reason, apart from the override note today's hook appends."""
    try:
        a, b = (json.loads(x)["hookSpecificOutput"] for x in (a, b))
    except (ValueError, KeyError, TypeError):
        return False
    ref, other = a["permissionDecisionReason"], b["permissionDecisionReason"]
    return a["permissionDecision"] == b["permissionDecision"] and \
        (ref == other or ref.startswith(other + OVERRIDE_NOTE))


def fresh(case, root, home):
    setup_repo(root, case["implement"])
    shutil.rmtree(home, ignore_errors=True)
    os.makedirs(home)


def check_equivalence(case, root, home, paths):
    """Run every path once on fresh copies of the case's inputs; the reference's output and exit code are what
    the others must match, and only the reference may write. Returns {path: {"result", "wrote"}}."""
    env, stdin = case_env(home), case_input(case, root)
    runs = {}
    for name, build in paths.items():
        argvs = build(case)
        if argvs is None:
            runs[name] = None
            continue
        fresh(case, root, home)
        before = snapshot(root, home)
        r = launch(argvs, root, env, stdin)
        runs[name] = dict(r, wrote=changed(before, snapshot(root, home)))
    ref = runs[REFERENCE]
    defect = DEFECTS.get(case["name"])
    verdicts = {}
    for name, r in runs.items():
        if r is None:
            verdicts[name] = {"result": "skipped: not built (no cargo)", "wrote": []}
            continue
        same = same_decision(ref["stdout"], r["stdout"]) if case.get("compare") == "decision" \
            else r["stdout"] == ref["stdout"]
        fixes = bool(defect) and defect[1] in ref["stdout"] and \
            r["stdout"] == ref["stdout"].replace(defect[1], defect[2])
        if name != REFERENCE and r["code"] != ref["code"]:
            result = f"refused: exit {r['code']}, {REFERENCE} exits {ref['code']}"
        elif not same and not fixes:
            result = "refused: output differs from " + REFERENCE
        elif name != REFERENCE and r["wrote"]:
            result = "refused: writes " + ", ".join(r["wrote"])
        elif name == REFERENCE and r["code"]:
            result = f"refused: {REFERENCE} itself exits {r['code']}"
        elif fixes:
            result = f"flagged: fixes a known defect in {REFERENCE}: {defect[0]}"
        else:
            result = "ok"
        verdicts[name] = {"result": result, "wrote": r["wrote"]}
    return verdicts


def clear_cold(argvs, scratch):
    """Make the next run cold: drop Python's bytecode caches, or run a fresh copy of the binary."""
    if argvs[0][0] == BINARY:
        os.makedirs(scratch, exist_ok=True)
        copy = os.path.join(scratch, f"jig-{time.perf_counter_ns()}")
        shutil.copy2(BINARY, copy)
        return [[copy] + a[1:] if a[0] == BINARY else a for a in argvs]
    for folder, dirs, _ in os.walk(CORE):
        dirs[:] = [d for d in dirs if d not in (".git", ".claude", "target", "node_modules")]
        for d in [d for d in dirs if d == "__pycache__"]:
            shutil.rmtree(os.path.join(folder, d), ignore_errors=True)
            dirs.remove(d)
    return argvs


def measure(case, argvs, root, home, samples, cold, scratch):
    env, stdin = case_env(home), case_input(case, root)
    cold_ns = []
    for _ in range(cold):
        cold_ns.append(launch(clear_cold(argvs, scratch), root, env, stdin)["ns"])
    for _ in range(WARMUP):
        launch(argvs, root, env, stdin)
    warm = [launch(argvs, root, env, stdin) for _ in range(samples)]
    processes = None
    if shutil.which("strace"):
        trace_dir = tempfile.mkdtemp(dir=scratch)
        processes = launch(argvs, root, env, stdin, trace_dir=trace_dir)["processes"]
    rss_kb = launch(argvs, root, env, stdin, rss_dir=tempfile.mkdtemp(dir=scratch))["rss_kb"]
    return {"warm": [r["ns"] for r in warm], "cold": cold_ns, "rss_kb": rss_kb, "processes": processes}


def median(values):
    s = sorted(values)
    if not s:
        return None
    mid = len(s) // 2
    return s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2


def p95(values):
    s = sorted(values)
    return s[max(0, -(-95 * len(s) // 100) - 1)] if s else None


def ms(ns):
    return "" if ns is None else f"{ns / 1e6:.2f}"


def report(rows, samples, cold, out=None):
    """The table every run prints; with out, also bench.md and bench.json (raw nanoseconds) there."""
    head = ["Case", "Path", "Result", "Warm median ms", "Warm p95 ms", "Cold median ms", "Peak RSS MB",
            "Processes", "Writes"]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        rss = f"{r['rss_kb'] / 1024:.1f}" if r.get("rss_kb") else ""
        procs = "" if r.get("processes") is None else str(r["processes"])
        lines.append(f"| {r['case']} | {r['path']} | {r['result']} | {ms(median(r['warm']))} | {ms(p95(r['warm']))} "
                     f"| {ms(median(r['cold']))} | {rss} | {procs} | {', '.join(r['wrote']) or 'none'} |")
    text = "\n".join(lines) + "\n"
    if out:
        os.makedirs(out, exist_ok=True)
        m = machine()
        meta = (f"{samples} warm samples after {WARMUP} discarded, {cold} cold; {m['cpu']}, {m['cores']} cores, "
                f"{m['platform']}; Python {m['python']}; Rust {m['rust']}.")
        with open(os.path.join(out, "bench.md"), "w") as f:
            f.write(f"# Benchmark\n\n{meta}\n\n{text}\nLimits:\n\n" + "".join(f"- {x}\n" for x in LIMITS))
        with open(os.path.join(out, "bench.json"), "w") as f:
            f.write(dumps(dict(m, samples=samples, cold=cold, warmup=WARMUP, limits=LIMITS, rows=rows)))
    return text


def rustc_version():
    if not shutil.which("rustc"):
        return None
    return subprocess.run(["rustc", "--version"], capture_output=True, text=True).stdout.strip() or None


def cpu_model():
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def machine():
    rustc = rustc_version()
    return {"cpu": cpu_model(), "cores": os.cpu_count(), "platform": platform.platform(),
            "python": platform.python_version(), "rust": f"release profile, {rustc}" if rustc else "not built"}


def build_rust():
    if "rust" in PATHS and shutil.which("cargo"):
        subprocess.run(["cargo", "build", "--release", "-q", "--manifest-path", os.path.join(CORE, "Cargo.toml")],
                       check=True)
    elif "rust" in PATHS:
        print("rust skipped: cargo not installed")


def main(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", nargs="?", choices=["fixtures"])
    p.add_argument("--check", action="store_true", help="check the paths agree; time nothing")
    p.add_argument("--samples", type=int, default=30, help="warm samples per path and case (default 30)")
    p.add_argument("--cold", type=int, default=5, help="cold samples per path and case (default 5)")
    p.add_argument("--out", help="folder for bench.md and bench.json")
    args = p.parse_args(argv)
    if args.command == "fixtures":
        write_fixtures()
        print(f"wrote {FIXTURES}")
        return
    build_rust()
    scratch = tempfile.mkdtemp(prefix="bench-")
    root, home = os.path.join(scratch, "repo"), os.path.join(scratch, "home")
    rows, refused = [], False
    try:
        for case in CASES:
            verdicts = check_equivalence(case, root, home, PATHS)
            for name, v in verdicts.items():
                print(f"{case['name']} | {name}: {v['result']}")
                refused = refused or v["result"].startswith("refused")
                row = {"case": case["name"], "path": name, "result": v["result"], "warm": [], "cold": [],
                       "rss_kb": None, "processes": None, "wrote": v["wrote"]}
                accepted = v["result"] == "ok" or v["result"].startswith("flagged")
                if accepted and not args.check:
                    fresh(case, root, home)
                    row.update(measure(case, PATHS[name](case), root, home, args.samples, args.cold, scratch),
                               result="timed" if v["result"] == "ok" else "timed; " + v["result"])
                rows.append(row)
            for name, build in BASELINES.items():
                argvs = build(case)
                if argvs and not args.check:
                    fresh(case, root, home)
                    rows.append(dict(case=case["name"], path=name, result="baseline", wrote=[],
                                     **measure(case, argvs, root, home, args.samples, args.cold, scratch)))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    if not args.check:
        print("\n" + report(rows, args.samples, args.cold, args.out), end="")
    sys.exit(1 if refused else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
