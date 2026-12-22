#!/usr/bin/env python3
"""Docs guard (PreToolUse on Write and Edit): keep the glossary and ADRs where the project put them.

Each project's settings (resolve.py finds them) name where its glossary and ADRs live
(`docs.glossary`, `docs.adr`). Some projects keep them outside the repository.
For those, creating a new GLOSSARY.md or ADR file inside the repository is denied, with the
place it belongs. Projects that keep them in the repository, and repositories without
settings, are never touched. The toggle is the paths in the settings.

Never breaks a session: any error allows the call and leaves a line in <claude home>/guard-errors.log.
"""
import os
import re
import sys

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.realpath(__file__))]
import claude_events  # noqa: E402
import resolve  # noqa: E402
try:
    import override
except Exception:
    override = None


def inside(path, folder):
    return path == folder or path.startswith(folder + os.sep)


def decide(path):
    """(reason to deny writing the file at path, settings warning), each None when there is none."""
    name = os.path.basename(path)
    kind = None
    if name == "GLOSSARY.md":
        kind = "glossary"
    elif re.search(r"/(adr|adrs|decisions)/", path, re.I) or re.match(r"ADR[-_]?\d+", name, re.I):
        kind = "adr"
    if not kind or os.path.exists(path):
        return None, None
    root, settings, warning = resolve.for_guard(path)
    target = ((settings or {}).get("docs") or {}).get(kind)
    if not target:
        return None, warning
    target = os.path.realpath(os.path.join(root, os.path.expanduser(target)))
    if inside(target, root) or inside(path, target):
        return None, warning
    label = "glossary" if kind == "glossary" else "ADRs"
    return f"This project keeps its {label} outside the repository, at {target}. Write it there instead.", warning


def main():
    data = claude_events.read()
    if data.get("tool_name") not in ("Write", "Edit"):
        return
    raw = (data.get("tool_input") or {}).get("file_path", "")
    reason, warning = decide(os.path.realpath(os.path.expanduser(raw)))
    deny = reason and not (override and override.lifted(data, "docs-guard", "docs-outside-repo"))
    note = override.note("docs-guard", "docs-outside-repo") if deny and override else ""
    claude_events.answer("PreToolUse", deny and "deny", f"docs-guard: {reason}{note}", warning)


if __name__ == "__main__":
    claude_events.guarded("docs-guard", main)
