"""What does a pack check written in Python say to `jig check`, and how does it hear the question?

Copy this file beside your check, and end the check with:

    from pack_check import answer, failed, needs_developer, passed

    def check(request):
        return passed("nothing to report")

    sys.exit(answer(check))

answer() reads the request on stdin, calls check with it and prints the answer. A request in another
version, an error in check, or a check that returns anything else exits nonzero with no answer, which
`jig check` never counts as a pass. What check prints becomes diagnostics, and so does what a program it
runs prints. The contract, for a check in any language, is in docs/pack-checks.md. Standard library only.
"""
import contextlib
import json
import os
import sys
from dataclasses import dataclass
from typing import Callable, Tuple

VERSION = 1


@dataclass(frozen=True)
class Request:
    check: str


@dataclass(frozen=True)
class Answer:
    result: str
    summary: str
    details: Tuple[str, ...] = ()


def one_line(text: str) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def _answer(result: str, summary: str, details: Tuple[str, ...]) -> Answer:
    return Answer(result, one_line(summary), tuple(one_line(d) for d in details))


def passed(summary: str, *details: str) -> Answer:
    return _answer("pass", summary, details)


def failed(summary: str, *details: str) -> Answer:
    return _answer("fail", summary, details)


def needs_developer(summary: str, *details: str) -> Answer:
    return _answer("needs developer", summary, details)


def read_request(text: str) -> Request:
    request = json.loads(text)
    version = request.get("version") if isinstance(request, dict) else None
    if version != VERSION:
        raise ValueError(f"this check reads request version {VERSION}, not {version}")
    return Request(check=request["check"])


@contextlib.contextmanager
def output_as_diagnostics():
    """Send stdout to stderr, for this process and the programs it starts."""
    stdout, stderr = sys.__stdout__.fileno(), sys.__stderr__.fileno()
    kept = os.dup(stdout)
    os.dup2(stderr, stdout)
    try:
        with contextlib.redirect_stdout(sys.stderr):
            yield
    finally:
        os.dup2(kept, stdout)
        os.close(kept)


def answer(check: Callable[[Request], Answer]) -> int:
    request = read_request(sys.stdin.read())
    with output_as_diagnostics():
        found = check(request)
    if not isinstance(found, Answer):
        raise TypeError(f"check returned {found!r}, not passed(), failed() or needs_developer()")
    print(json.dumps({"version": VERSION, "result": found.result, "summary": found.summary,
                      "details": list(found.details)}))
    return 0
