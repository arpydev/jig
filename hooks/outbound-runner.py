"""Run the packs' outbound checks for `jig guard`, one JSON line per answer.

The request on stdin holds the folder of checks, the outgoing text (or the connector's input as data), the folder of
the call, each command segment's readings, and the built-in write jig already found. The answers are the write to ask
about, then each check's deny reason, then each check's warnings, then done. A check that says `OVERRIDABLE = False`
has its deny marked final, which no typed override lifts. jig stops this program at its time limit
and names every check with no warnings line. Anything a check prints goes to stderr.
"""
import glob
import importlib.util
import inspect
import json
import os
import re
import sys

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.realpath(__file__))]
import claude_events  # noqa: E402

ANSWERS = os.dup(1)
os.dup2(2, 1)


def say(**answer):
    os.write(ANSWERS, (json.dumps(answer) + "\n").encode())


def guarded(name, call, **failed):
    """What a check answers, or failed when it crashes, with its name sent back and the error in the log."""
    try:
        return call()
    except BaseException as error:
        claude_events.note("outbound-guard", error, f"{name} check: ")
        say(name=name, failed=True, **failed)
        return None


def load(path):
    spec = importlib.util.spec_from_file_location(os.path.basename(path)[:-3].replace("-", "_"), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def writes_of(module):
    try:
        return [(re.compile(p) if isinstance(p, str) else p, label) for p, label in getattr(module, "WRITES", [])]
    except (TypeError, ValueError, re.error):
        return []


def pack_write(modules, segments, known):
    writes = [write for _, module in modules for write in writes_of(module)]
    for readings in segments[:known["segment"]] if known else segments:
        for pattern, label in writes:
            if any(pattern.search(text) for text in readings):
                return label
    return None


def check(module, text, cwd):
    own = getattr(module, "check", None)
    if not own:
        return None
    reason = own(text, cwd) if len(inspect.signature(own).parameters) > 1 else own(text)
    return str(reason) if reason else None


def warn(module, text, cwd):
    return [str(line) for line in getattr(module, "warn", lambda *_: [])(text, cwd) or []]


def main():
    request = json.load(sys.stdin)
    modules = []
    for path in sorted(glob.glob(os.path.join(glob.escape(request["dir"]), "*.py"))):
        name = os.path.basename(path)[:-3].replace("_", "-")
        module = guarded(name, lambda: load(path), warn=[])
        if module:
            modules.append((name, module))
    known = request["known"]
    label = pack_write(modules, request["segments"], known) or (known or {}).get("label")
    say(write=None if label is None else str(label))
    if label is not None:
        text = request["text"]
        if text is None:
            text = json.dumps(request["data"], ensure_ascii=False)
        for name, module in modules:
            final = {} if getattr(module, "OVERRIDABLE", True) else {"final": True}
            say(name=name, deny=guarded(name, lambda: check(module, text, request["cwd"])), **final)
        for name, module in modules:
            lines = guarded(name, lambda: warn(module, text, request["cwd"]), warn=[])
            if lines is not None:
                say(name=name, warn=lines)
    say(done=True)


if __name__ == "__main__":
    main()
