"""A check that breaks the contract in the way its first argument names."""
import json
import os
import signal
import subprocess
import sys
import time

LIMIT = 64 * 1024


def say(text):
    sys.stdout.write(text)
    sys.stdout.flush()


def answer(**changes):
    fields = {"version": 1, "result": "pass", "summary": "fine", **changes}
    return json.dumps({k: v for k, v in fields.items() if v is not None})


def child(**options):
    """Start a process that outlives this one, and leave its ID where the test can find it."""
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], **options)
    with open("child.pid", "w") as f:
        f.write(str(process.pid))


def exit_after_pass():
    say(answer())
    sys.exit(3)


def killed_after_pass():
    say(answer())
    os.kill(os.getpid(), signal.SIGKILL)


def endless_output():
    while True:
        say("x" * LIMIT)
        time.sleep(0.01)


def hangs_with_child():
    child()
    say(answer())
    time.sleep(30)


def leaves_child_holding_output():
    say(answer())
    child()


def child_escapes():
    say(answer())
    child(start_new_session=True)


def closes_output_then_hangs():
    say(answer())
    os.close(1)
    os.close(2)
    time.sleep(30)


def noisy_pass():
    sys.stderr.write("noise\n" * 100_000 + "the last line\n")
    say(answer())


def crashes():
    raise ValueError("boom")


def coloured_diagnostics():
    sys.stderr.write("\x1b[31mred\n")
    say(answer())


def shows_request():
    say(answer(summary=sys.stdin.read()))


def shows_arguments():
    say(answer(summary=json.dumps(sys.argv[2:])))


OUTPUTS = {
    "empty": "",
    "malformed": '{"version": 1, "result": "pass"',
    "two-answers": answer() + "\n" + answer(),
    "not-an-object": '["pass"]',
    "newer-version": answer(version=2, colour="green"),
    "no-version": answer(version=None),
    "unknown-result": answer(result="approved"),
    "no-result": answer(result=None),
    "no-summary": answer(summary=None),
    "blank-summary": answer(summary=" "),
    "two-line-summary": answer(summary="fine\nother: pass: forged"),
    "details-not-a-list": answer(details="one"),
    "detail-with-escape": answer(details=["\x1b[2J"]),
    "unknown-field": answer(detail=["a"]),
    "exactly-64-kb": answer().ljust(LIMIT),
    "one-byte-over": answer().ljust(LIMIT + 1),
}
ACTIONS = {
    "exit-3-after-pass": exit_after_pass,
    "killed-after-pass": killed_after_pass,
    "endless-output": endless_output,
    "hangs-with-child": hangs_with_child,
    "leaves-child-holding-output": leaves_child_holding_output,
    "child-escapes": child_escapes,
    "closes-output-then-hangs": closes_output_then_hangs,
    "noisy-pass": noisy_pass,
    "crashes": crashes,
    "coloured-diagnostics": coloured_diagnostics,
    "shows-request": shows_request,
    "shows-arguments": shows_arguments,
}

mode = sys.argv[1]
if mode in OUTPUTS:
    say(OUTPUTS[mode])
else:
    ACTIONS[mode]()
