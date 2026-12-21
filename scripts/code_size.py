#!/usr/bin/env python3
"""Print one `path:line` per line past a size limit, for the ratchet's size rules.

Usage (from the repository root):
  code_size.py files       each line past 400 in a .py, .rs or .sh file
  code_size.py functions   each line past 50 in a Python function, tests excluded

Files are the ones git tracks or would add; `upstream/` copies are skipped.
Standard library only.
"""
import ast
import os
import subprocess
import sys

FILE_LIMIT = 400
FUNCTION_LIMIT = 50
EXTENSIONS = (".py", ".rs", ".sh")


def tracked():
    out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                         capture_output=True, text=True, check=True).stdout
    paths = sorted(set(filter(None, out.split("\0"))))
    return [p for p in paths if p.endswith(EXTENSIONS) and "upstream" not in p.split("/") and os.path.isfile(p)]


def read(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def long_files(paths):
    for path in paths:
        lines = len(read(path).splitlines())
        for n in range(FILE_LIMIT + 1, lines + 1):
            print(f"{path}:{n}")


def past_limit(tree):
    lines = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            lines.update(range(node.lineno + FUNCTION_LIMIT, node.end_lineno + 1))
    return lines


def long_functions(paths):
    for path in paths:
        if not path.endswith(".py") or path.split("/")[0] == "tests":
            continue
        try:
            tree = ast.parse(read(path))
        except SyntaxError:
            continue
        for n in sorted(past_limit(tree)):
            print(f"{path}:{n}")


def main(argv):
    if argv not in (["files"], ["functions"]):
        sys.exit(__doc__)
    paths = tracked()
    if argv == ["files"]:
        long_files(paths)
    else:
        long_functions(paths)


if __name__ == "__main__":
    main(sys.argv[1:])
