#!/usr/bin/env python3
"""Run a folder's unittest modules in parallel processes; fail if any module fails.

Usage (from the repository root):
  parallel_tests.py <tests folder> [-j N]

Each `test*.py` module runs as `python3 -m unittest discover -s <folder> -p <module>`, so it
imports its siblings exactly as a plain `unittest discover -s <folder>` does. N defaults to the
CPU count. The largest modules start first. A failing module's full output is printed; a passing
one only counts towards the summary line, which also names the five slowest modules with their seconds. Standard library only.
"""
import argparse
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor


def run_module(folder, name):
    start = time.time()
    r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", folder, "-p", name],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    out = r.stdout + r.stderr
    ran = re.search(r"^Ran (\d+) tests?", out, re.M)
    return name[:-3], r.returncode == 0, int(ran.group(1)) if ran else 0, out, time.time() - start


def main(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder")
    p.add_argument("-j", type=int, default=os.cpu_count() or 1)
    args = p.parse_args(argv)
    names = [n for n in os.listdir(args.folder) if n.startswith("test") and n.endswith(".py")]
    if not names:
        print(f"no test modules (test*.py) in {args.folder}", file=sys.stderr)
        return 1
    names.sort(key=lambda n: -os.path.getsize(os.path.join(args.folder, n)))
    start = time.time()
    with ThreadPoolExecutor(max_workers=max(1, args.j)) as pool:
        results = list(pool.map(lambda n: run_module(args.folder, n), names))
    failed = sorted(r for r in results if not r[1])
    for name, _, _, out, _ in failed:
        print(f"===== {name} =====\n{out.rstrip()}\n")
    tests = sum(r[2] for r in results)
    slowest = ", ".join(f"{r[0]} {r[4]:.1f} s" for r in sorted(results, key=lambda r: -r[4])[:5])
    summary = (f"{len(results)} modules, {tests} tests in {time.time() - start:.1f} s ({max(1, args.j)} processes);"
               f" slowest: {slowest}")
    if failed:
        print(f"FAILED: {', '.join(r[0] for r in failed)} ({summary})")
        return 1
    print(f"OK: {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
