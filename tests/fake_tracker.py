"""A stand-in for `gh` that keeps issues in a JSON file, for tests that publish. FAKE_TRACKER names the file; while
FAKE_GH_STOPS_AT is an issue's number, gh saves that issue and is then killed, so its caller never hears about it."""
import json
import os
import signal
import stat
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
EMPTY = {"issues": [], "labels": [], "links": []}


def read(path):
    if not os.path.exists(path):
        return EMPTY
    with open(path) as f:
        return json.load(f)


def save(path, tracker):
    with open(path, "w") as f:
        json.dump(tracker, f)


def option(args, name):
    return args[args.index(name) + 1]


def create(tracker, args):
    number = len(tracker["issues"]) + 1
    tracker["issues"].append({"number": number, "title": option(args, "--title"), "body": option(args, "--body"),
                              "label": option(args, "--label")})
    return f"https://example.test/issues/{number}"


def answer(tracker, args):
    if args[:2] == ["issue", "list"]:
        return json.dumps([{"number": i["number"], "title": i["title"]} for i in tracker["issues"]])
    if args[:2] == ["label", "list"]:
        return json.dumps([{"name": name} for name in tracker["labels"]])
    if args[:2] == ["label", "create"]:
        tracker["labels"].append(args[2])
        return ""
    if args[:2] == ["issue", "create"]:
        return create(tracker, args)
    if args[0] == "api" and "--jq" in args:
        return args[1].rsplit("/", 1)[1]
    if args[0] == "api":
        tracker["links"].append([args[3], args[5]])
        return ""
    sys.exit(f"the fake gh doesn't know: {args}")


def main():
    path, args = os.environ["FAKE_TRACKER"], sys.argv[1:]
    tracker = read(path)
    said = answer(tracker, args)
    save(path, tracker)
    if args[:2] == ["issue", "create"] and os.environ.get("FAKE_GH_STOPS_AT") == str(len(tracker["issues"])):
        os.kill(os.getpid(), signal.SIGKILL)
    print(said)


def install(folder):
    path = os.path.join(folder, "gh")
    with open(path, "w") as f:
        f.write(f"#!{sys.executable}\nimport sys\nsys.path.insert(0, {HERE!r})\n"
                "import fake_tracker\nfake_tracker.main()\n")
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
