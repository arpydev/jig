#!/usr/bin/env python3
"""A gh that keeps workflow runs, drafts and releases in $FAKE_GH/state.json and puts tags in a local bare origin.

It copies what GitHub documents: a run builds the commit its branch is at when it is dispatched, a draft has no tag,
and publishing it creates a lightweight tag at its target. A test sets state.json's "say" to change what happens:
  build: <conclusion>            how the next build ends (default success)
  fail: [<command>, ...]         commands that fail before they do anything, such as "release edit"
  late: [<command>, ...]         commands that do it, then report a failure
  push: <command>                a commit reaches the origin's main just before this command
  lose, damage, add, foreign: <file>  the download loses, damages or gains a file, or one was attested elsewhere
  tagged: true                   someone tags an older commit just before the release is published
  silent: true                   the dispatch does not say which run it started
"""
import hashlib
import json
import os
import re
import subprocess
import sys

HOME = os.environ["FAKE_GH"]
STATE = os.path.join(HOME, "state.json")
ORIGIN = os.path.join(HOME, "origin.git")
VALUED = {"--json", "--jq", "--limit", "--workflow", "--commit", "--branch", "--event", "--ref", "--raw-field", "--name", "--dir",
          "--target", "--title", "--notes", "--interval", "--repo", "--hostname", "--signer-workflow", "--source-ref",
          "--source-digest"}


class Failed(Exception):
    pass


def git(*args):
    return subprocess.run(["git", "-C", ORIGIN, *args], capture_output=True, text=True, check=True).stdout.strip()


def parse(argv):
    words, flags, rest = [], {}, iter(argv)
    for arg in rest:
        if arg in VALUED:
            flags[arg] = next(rest)
        elif arg.startswith("--"):
            flags[arg] = True
        else:
            words.append(arg)
    return words, flags


def show(rows, flags):
    """The one jq shape release.sh uses: some of the --json fields, joined with "|"."""
    fields = re.findall(r"\.([A-Za-z]+)", flags["--jq"])
    if not set(fields) <= set(flags["--json"].split(",")):
        raise Failed(f"--jq reads fields --json does not ask for: {fields}")
    for row in rows:
        print("|".join(str(row[f]).lower() if isinstance(row[f], bool) else str(row[f]) for f in fields))


def push_to_main():
    tree = git("rev-parse", "main^{tree}")
    git("update-ref", "refs/heads/main", git("commit-tree", tree, "-p", "main", "-m", "Add something else"))


def found(rows, value, key):
    match = next((r for r in rows if str(r[key]) == value), None)
    if match is None:
        raise Failed("not found")
    return match


def run_list(state, words, flags):
    runs = [r for r in state["runs"] if r["headSha"] == flags["--commit"] and r["headBranch"] == flags["--branch"]
            and flags["--workflow"] == "binaries.yml" and flags["--event"] == "workflow_dispatch"]
    show(reversed(runs), flags)


def workflow_run(state, words, flags):
    if words[2:] != ["binaries.yml"]:
        raise Failed("no such workflow")
    number = 100 + len(state["runs"])
    url = f"https://github.com/arpydev/jig/actions/runs/{number}"
    state["runs"].append({"databaseId": number, "url": url, "status": "in_progress", "conclusion": "",
                          "headBranch": flags["--ref"],
                          "headSha": git("rev-parse", flags["--ref"]),
                          "displayTitle": "Binaries " + flags["--raw-field"].removeprefix("version=")})
    if not state["say"].get("silent"):
        print(url)


def run_view(state, words, flags):
    show([found(state["runs"], words[2], "databaseId")], flags)


def run_watch(state, words, flags):
    run = found(state["runs"], words[2], "databaseId")
    if run["status"] != "completed":
        run.update(status="completed", conclusion=state["say"].get("build", "success"))
    if run["conclusion"] != "success":
        raise Failed("the run failed")


def run_download(state, words, flags):
    run, say = found(state["runs"], words[2], "databaseId"), state["say"]
    version = run["displayTitle"].split()[1]
    if flags["--name"] != "candidate" or run["status"] != "completed":
        raise Failed("no valid artifacts found to download")
    files = {f"jig-{version}-{p}": f"{version} {p} {run['headSha']}\n" for p in ("linux-x86_64", "linux-arm64")}
    if say.get("add"):
        files[say["add"]] = "extra\n"
    digests = {name: hashlib.sha256(text.encode()).hexdigest() for name, text in files.items()}
    for name, digest in digests.items():
        ref = "refs/heads/feature" if name == say.get("foreign") else f"refs/heads/{run['headBranch']}"
        state["attested"][digest] = [ref, run["headSha"]]
    files["SHA256SUMS"] = "".join(f"{d}  {n}\n" for n, d in digests.items())
    files.pop(say.get("lose"), None)
    if say.get("damage"):
        files[say["damage"]] += "damaged"
    for name, text in files.items():
        with open(os.path.join(flags["--dir"], name), "w") as f:
            f.write(text)


def attestation_verify(state, words, flags):
    with open(words[2], "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    if state["attested"].get(digest) != [flags["--source-ref"], flags["--source-digest"]]:
        raise Failed("no attestations match")


def release_list(state, words, flags):
    show([{**r, "isDraft": True} for r in state["drafts"]] + [{**r, "isDraft": False} for r in state["releases"]], flags)


def release_delete(state, words, flags):
    state["drafts"].remove(found(state["drafts"], words[2], "tagName"))


def release_create(state, words, flags):
    if not flags.get("--draft"):
        raise Failed("this would publish at once")
    state["drafts"].append({"tagName": words[2], "files": sorted(os.path.basename(p) for p in words[3:]),
                            "target": flags["--target"], "title": flags["--title"], "notes": flags["--notes"]})


def release_edit(state, words, flags):
    if not flags.get("--draft=false"):
        raise Failed("nothing to change")
    draft = found(state["drafts"], words[2], "tagName")
    if state["say"].get("tagged"):
        git("tag", draft["tagName"], "main~1")
    if draft["tagName"] not in git("tag").split():
        git("tag", draft["tagName"], draft["target"])
    state["drafts"].remove(draft)
    state["releases"].append(draft)


COMMANDS = {f.__name__.replace("_", " "): f for f in (
    run_list, workflow_run, run_view, run_watch, run_download, attestation_verify, release_list, release_delete,
    release_create, release_edit)}


def main(argv):
    words, flags = parse(argv)
    name = " ".join(words[:2])
    with open(STATE) as f:
        state = json.load(f)
    state["calls"].append(name)
    say = state["say"]
    try:
        if name in say.get("fail", []):
            raise Failed("HTTP 502")
        if name == say.get("push"):
            push_to_main()
        COMMANDS[name](state, words, flags)
        if name in say.get("late", []):
            raise Failed("HTTP 504")
    except Failed as e:
        print(e, file=sys.stderr)
        return 1
    finally:
        with open(STATE, "w") as f:
            json.dump(state, f)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
