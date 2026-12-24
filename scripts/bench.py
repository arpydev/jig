#!/usr/bin/env python3
"""Benchmark `jig` and the stage guard, and hold them to an older checkout's scripts.

  bench.py fixtures              rewrite tests/fixtures/bench from the seed
  bench.py --check               check that the paths agree on the same inputs; time nothing
  bench.py [--before REF] [--samples N] [--cold N] [--out DIR]
                                 check first, then time every path; print a table, and with --out
                                 write bench.md and bench.json there

Paths: python-current (stage-guard.py, for the hook cases), rust (target/release/jig) and, with --before,
python-before (drive.py and stage-guard.py at that Git ref, which must still have the driver's commands: what a
replaced path is held to). It refuses to time a path that fails, writes on a read-only case, or prints something
other than the first path of its case. Cold = caches cleared (Python __pycache__,
a fresh copy of the binary); warm = after three discarded runs. Limits: WSL2 or a laptop is noisy, and the page
cache is not dropped. There is no timing gate.
"""
import argparse
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_fixtures import CORE, FIXTURES, SESSION, SPECS, dumps, event_text, prepare_claim, setup_repo, \
    write_fixtures  # noqa: E402

DRIVE = os.path.join(CORE, "skills", "implement-spec", "scripts", "drive.py")
STAGE_GUARD = os.path.join(CORE, "hooks", "stage-guard.py")
HOOKS_JSON = os.path.join(CORE, "hooks", "hooks.json")
BINARY = os.path.join(CORE, "target", "release", "jig")


def base_env(home):
    env = {k: v for k, v in os.environ.items() if k not in ("JIG_SESSION_ID", "CLAUDE_CODE_SESSION_ID")}
    env.update(CLAUDE_HOME=home, JIG_BIN_DIR=os.path.dirname(BINARY))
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
CASES += [{"name": "brief bench10", "kind": "brief", "spec": "bench10", "implement": "active"},
          {"name": "claim benchdone", "kind": "claim", "spec": "benchdone", "ticket": "3", "implement": "active"}]
CASES += [{"name": "pre-tool ls (run active)", "kind": "pre-tool", "event": "ls", "implement": "active"},
          {"name": "pre-tool ls (stage over)", "kind": "pre-tool", "event": "ls", "implement": "over",
           "compare": "decision"},
          {"name": "pre-tool stage.py (stage over)", "kind": "pre-tool", "event": "stage", "implement": "over"}]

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


def run_args(case):
    return [case["spec"], *([case["ticket"]] if "ticket" in case else [])]


def python(case, core):
    def script(path):
        return os.path.join(core, os.path.relpath(path, CORE))
    if case["kind"] == "pre-tool":
        return [[sys.executable, script(STAGE_GUARD)]]
    command = "worktree" if case["kind"] == "claim" else case["kind"]
    return [[sys.executable, script(DRIVE), command, *run_args(case)]]


def python_current(case):
    """The hook is the only Python left to time; [] for a case that has no such path."""
    return python(case, CORE) if case["kind"] == "pre-tool" else []


def rust(case):
    args = ["bench-pre-tool"] if case["kind"] == "pre-tool" else [case["kind"], *run_args(case)]
    return [[BINARY, *args]] if os.path.exists(BINARY) else None


def paths_with(before, scratch):
    """PATHS, led by the scripts as they were at the Git ref <before>, when one is given."""
    if not before:
        return PATHS
    core = os.path.join(scratch, "before")
    archive = os.path.join(scratch, "before.tar")
    subprocess.run(["git", "-C", CORE, "archive", "-o", archive, before], check=True)
    shutil.unpack_archive(archive, core)
    return {"python-before": lambda case: python(case, core), **PATHS}


def python_chain(case):
    """Every PreToolUse hook hooks.json runs on a Bash call, in order: today's full cost of one Bash call."""
    if case["kind"] != "pre-tool":
        return None
    with open(HOOKS_JSON) as f:
        entries = json.load(f)["entries"]
    hooks = os.path.join(CORE, "hooks")
    return [[a.replace("{hooks}", hooks) for a in shlex.split(e["command"])] for e in entries
            if e["event"] == "PreToolUse" and re.fullmatch(e.get("matcher") or ".*", "Bash")]


PATHS = {"python-current": python_current, "rust": rust}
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
    process count; with rss_dir, the largest peak RSS (None without GNU time). wait() has no timeout: with one it
    polls up to 50 ms apart, which rounds every time up."""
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
            stop = threading.Timer(LAUNCH_TIMEOUT, p.kill)
            stop.start()
            p.wait()
            took = time.perf_counter_ns() - start
            stop.cancel()
            if took >= LAUNCH_TIMEOUT * 1e9:
                raise RuntimeError(f"{shlex.join(argv)} ran over {LAUNCH_TIMEOUT} s")
            result["ns"] += took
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
    if case["kind"] == "claim":
        prepare_claim(root, case["spec"], case["ticket"])
    shutil.rmtree(home, ignore_errors=True)
    os.makedirs(home)


def check_equivalence(case, root, home, paths):
    """Run every path of the case once on fresh copies of its inputs. The first is the reference: the others must
    match its output and exit code. Outside a claim only the Python paths may write, and a claim must write what
    the reference does. Returns {path: {"result", "wrote"}}."""
    env, stdin = case_env(home), case_input(case, root)
    runs = {}
    for name, build in paths.items():
        argvs = build(case)
        if argvs == []:
            continue
        if argvs is None:
            runs[name] = None
            continue
        fresh(case, root, home)
        before = snapshot(root, home)
        r = launch(argvs, root, env, stdin)
        runs[name] = dict(r, wrote=changed(before, snapshot(root, home)))
    reference = next((name for name, r in runs.items() if r), None)
    skipped = {"result": "skipped: not built (no cargo)", "wrote": []}
    return {name: {"result": verdict(case, name, r, reference, runs[reference]), "wrote": r["wrote"]} if r else skipped
            for name, r in runs.items()}


def verdict(case, name, r, reference, ref):
    defect = DEFECTS.get(case["name"])
    same = same_decision(ref["stdout"], r["stdout"]) if case.get("compare") == "decision" \
        else r["stdout"] == ref["stdout"]
    fixes = bool(defect) and defect[1] in ref["stdout"] and \
        r["stdout"] == ref["stdout"].replace(defect[1], defect[2])
    may_write = case["kind"] == "claim" or name.startswith("python-")
    if name != reference and r["code"] != ref["code"]:
        return f"refused: exit {r['code']}, {reference} exits {ref['code']}"
    if not same and not fixes:
        return "refused: output differs from " + reference
    if r["wrote"] != (ref["wrote"] if may_write else []):
        return "refused: writes " + (", ".join(r["wrote"]) or "nothing")
    if name == reference and r["code"]:
        return f"refused: {reference} itself exits {r['code']}"
    return f"flagged: fixes a known defect in {reference}: {defect[0]}" if fixes else "ok"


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

    def once(argvs, **dirs):
        if case["kind"] == "claim":
            fresh(case, root, home)
        return launch(argvs, root, env, stdin, **dirs)
    cold_ns = [once(clear_cold(argvs, scratch))["ns"] for _ in range(cold)]
    for _ in range(WARMUP):
        once(argvs)
    warm = [once(argvs) for _ in range(samples)]
    processes = once(argvs, trace_dir=tempfile.mkdtemp(dir=scratch))["processes"] if shutil.which("strace") else None
    rss_kb = once(argvs, rss_dir=tempfile.mkdtemp(dir=scratch))["rss_kb"]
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
    p.add_argument("--before", metavar="REF", help="also run the scripts as they were at this Git ref")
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
        paths = paths_with(args.before, scratch)
        for case in CASES:
            verdicts = check_equivalence(case, root, home, paths)
            for name, v in verdicts.items():
                print(f"{case['name']} | {name}: {v['result']}")
                refused = refused or v["result"].startswith("refused")
                row = {"case": case["name"], "path": name, "result": v["result"], "warm": [], "cold": [],
                       "rss_kb": None, "processes": None, "wrote": v["wrote"]}
                accepted = v["result"] == "ok" or v["result"].startswith("flagged")
                if accepted and not args.check:
                    fresh(case, root, home)
                    row.update(measure(case, paths[name](case), root, home, args.samples, args.cold, scratch),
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
