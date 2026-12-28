"""Plan and prove a change to a checkout's Rust modules and what they depend on.

Usage (run inside the checkout):
  rust_modules.py plan <changes.json> <plan.json> [--base REF]
  rust_modules.py proof <plan.json> <proof.json> [--base REF]

<changes.json> lists what will change, test-only modules left out:
  {"modules": {"add": ["shop::stock"], "remove": []},
   "dependencies": {"add": [["shop::stock", "shop::pricing"]], "remove": []},
   "crates": []}
The crates checked are those the list names, plus any in `crates`; with no name at all, every crate.

`plan` writes the plan diagram's graph and, beside it (…before.json), the whole graph at the commit the branch
started from. `proof` writes what really changed in the checked crates and the whole graph now (…after.json),
or `unverified` with the reason. compare.mjs decides whether the two match.
"""
import argparse
import contextlib
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "..", "ast", "scripts"))
import code_index  # noqa: E402
import extract_rust  # noqa: E402

KIND = "rust-modules"
PATTERNS = [f":(glob)**/{name}" for name in ("*.rs", *code_index.RUST_CONFIGS)]
SAME = ("tool", "version", "platform", "settings")
ACTIONS = (("add", "added"), ("remove", "removed"))
AROUND = 2


def fail(message):
    print(f"rust_modules.py: {message}", file=sys.stderr)
    sys.exit(2)


def git(root, *args):
    r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, errors="replace")
    if r.returncode:
        fail(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, value):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(value, f, indent=2)


def beside(path, old, new):
    folder, name = os.path.split(os.path.abspath(path))
    if not name.endswith(f"{old}.json"):
        fail(f"{path} must end in {old}.json")
    return os.path.join(folder, f"{name[:-len(old) - 5]}{new}.json")


def committed_head(root):
    dirty = git(root, "status", "--porcelain", "--untracked-files=all", "--", *PATTERNS).strip()
    if dirty:
        fail(f"commit the Rust and Cargo files first:\n{dirty}")
    return git(root, "rev-parse", "HEAD").strip()


def base_commit(root, ref):
    """The commit the branch started from, and the ref it was found by."""
    if not ref:
        head = subprocess.run(["git", "-C", root, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD"],
                              capture_output=True, text=True)
        ref = head.stdout.strip() or "origin/main"
    return git(root, "merge-base", "HEAD", ref).strip(), ref


@contextlib.contextmanager
def checkout_of(root, commit):
    with tempfile.TemporaryDirectory() as tmp:
        folder = os.path.join(tmp, "base")
        git(root, "worktree", "add", "-q", "--detach", folder, commit)
        try:
            yield folder
        finally:
            git(root, "worktree", "remove", "--force", folder)


def snapshot(folder, commit, path):
    """Take the graph of the checkout in `folder`, which is at `commit`, and save it."""
    found = code_index.module_graph(code_index.checkout(folder), None)
    analysis = found["analysis"]
    record = {"commit": commit, "snapshot": found["snapshot"], "analysis": {k: analysis.get(k) for k in SAME},
              "error": analysis["error"],
              "graph": {k: found[k] for k in ("modules", "dependencies", "unresolved", "unreached")}}
    write_json(path, record)
    return record


def saved_before(path, commit):
    """The graph already saved for `commit`, or None when the base has moved or it failed."""
    record = read_json(path) if os.path.exists(path) else {}
    return record if record.get("commit") == commit and not record.get("error") else None


def current_analysis(root):
    try:
        return {k: extract_rust.analysis(root)[k] for k in SAME}
    except code_index.NoTool:
        return None


def crate_of(module):
    return module.split("::")[0]


def all_crates(graph):
    return sorted({crate_of(m["id"]) for m in graph["modules"]})


def is_test(cfg):
    """Whether a condition only holds in tests: `test`, or `all(…)` holding it, or `any(…)` of nothing else."""
    if not cfg or cfg == "test":
        return cfg == "test"
    kind, _, inside = cfg.partition("(")
    if kind not in ("all", "any"):
        return False
    parts, depth, start = [], 0, 0
    inside = inside[:-1]
    for at, char in enumerate(inside):
        depth += {"(": 1, ")": -1}.get(char, 0)
        if char == "," and not depth:
            parts.append(inside[start:at])
            start = at + 1
    held = [is_test(p.strip()) for p in [*parts, inside[start:]]]
    return any(held) if kind == "all" else all(held)


def product(graph):
    """The modules and dependencies that are not only built for tests."""
    cfgs = {m["id"]: m["cfg"] for m in graph["modules"]}

    def built(module):
        names = module.split("::")
        return not any(is_test(cfgs.get("::".join(names[:n]))) for n in range(1, len(names) + 1))

    modules = {m["id"]: m for m in graph["modules"] if built(m["id"])}
    dependencies = {(d["from"], d["to"]): d for d in graph["dependencies"]
                    if d["from"] in modules and d["to"] in modules and not all(is_test(s["cfg"]) for s in d["sites"])}
    return modules, dependencies


def coverage_gap(graph, crates):
    """Why the graph can't vouch for one of `crates`, or None."""
    for gap in graph["unresolved"]:
        if crate_of(gap["module"]) in crates:
            return f"{gap['name']} in {gap['file']}:{gap['line']} leads nowhere"
    for root in graph["modules"]:
        if root["id"] in crates:
            folder = os.path.dirname(root["file"])
            for path in graph["unreached"]:
                if not folder or path.startswith(f"{folder}/"):
                    return f"no module of {root['id']} loads {path}"
    return None


def planned(listed):
    """The changes list, with every key present and each dependency a pair."""
    changes = {kind: {action: listed.get(kind, {}).get(action, []) for action, _ in ACTIONS}
               for kind in ("modules", "dependencies")}
    changes["dependencies"] = {a: [list(pair) for pair in pairs] for a, pairs in changes["dependencies"].items()}
    return changes


def named_crates(changes, listed, graph):
    named = [m for action, _ in ACTIONS for m in changes["modules"][action]]
    named += [m for action, _ in ACTIONS for pair in changes["dependencies"][action] for m in pair]
    return sorted({*map(crate_of, named), *listed}) or all_crates(graph)


def misfits(changes, graph, crates):
    """What in the list doesn't fit the code as it is."""
    modules, dependencies = product(graph)
    added = set(changes["modules"]["add"])
    found = [f"crate {c} is not in the code" for c in crates
             if c not in all_crates(graph) and c not in map(crate_of, added)]
    found += [f"module {m} already exists" for m in changes["modules"]["add"] if m in modules]
    found += [f"there is no module {m}" for m in changes["modules"]["remove"] if m not in modules]
    for a, b in changes["dependencies"]["add"]:
        if (a, b) in dependencies:
            found.append(f"dependency {a} -> {b} already exists")
        found += [f"dependency {a} -> {b}: {end} is neither in the code nor added"
                  for end in (a, b) if end not in modules and end not in added]
    found += [f"there is no dependency {a} -> {b}" for a, b in changes["dependencies"]["remove"]
              if (a, b) not in dependencies]
    return found


def drawn(modules, dependencies):
    """A graph of marked modules and dependencies; a module only at the end of a dependency is unchanged."""
    ends = {end: "unchanged" for pair in dependencies for end in pair}
    return {"nodes": [{"id": m, "label": m, "mark": mark} for m, mark in sorted({**ends, **modules}.items())],
            "edges": [{"from": a, "to": b, "label": "", "mark": mark} for (a, b), mark in sorted(dependencies.items())]}


def changed(before, after, changes, crates):
    """What differs in `crates`, and each planned change that didn't happen as `unchanged`."""
    marked = []
    for kind, old, new in zip(("modules", "dependencies"), product(before), product(after)):
        wanted = {tuple(x) if kind == "dependencies" else x for action, _ in ACTIONS for x in changes[kind][action]}
        marks = {}
        for key in {*old, *new, *wanted}:
            if crate_of(key[0] if kind == "dependencies" else key) not in crates:
                continue
            if (key in old) != (key in new):
                marks[key] = "added" if key in new else "removed"
            elif key in wanted and key in new:
                marks[key] = "unchanged"
        marked.append(marks)
    return drawn(*marked)


def source_lines(root, graph, old, new):
    """Save beside each change the lines behind it: a removal's from `old`, the rest from `new`."""
    files = {}
    for item in [*graph["nodes"], *graph["edges"]]:
        record = old if item["mark"] == "removed" else new
        if not record:
            continue
        modules, dependencies = product(record["graph"])
        if "from" in item:
            sites = dependencies.get((item["from"], item["to"]), {}).get("sites", [])
        else:
            module = modules.get(item["id"])
            sites = [module["declared"] or module] if module else []
        item["sources"] = []
        for site in sites:
            key = record["commit"], site["file"]
            if key not in files:
                files[key] = git(root, "show", f"{key[0]}:{key[1]}").splitlines()
            first = max(site["line"] - AROUND, 1)
            text = files[key][first - 1:site["line"] + AROUND]
            item["sources"].append({"file": site["file"], "line": site["line"], "commit": record["commit"],
                                    "lines": [[first + n, line] for n, line in enumerate(text)]})


def plan(root, args):
    listed = read_json(args.source)
    committed_head(root)
    commit, ref = base_commit(root, args.base)
    path = beside(args.out, "plan", "before")
    before = saved_before(path, commit)
    if not before or before["analysis"] != current_analysis(root):
        with checkout_of(root, commit) as folder:
            before = snapshot(folder, commit, path)
    if before["error"]:
        fail(f"can't read the code at {commit[:7]}: {before['error']}")
    changes = planned(listed)
    crates = named_crates(changes, listed.get("crates", []), before["graph"])
    problems = misfits(changes, before["graph"], crates)
    gap = coverage_gap(before["graph"], crates)
    if gap:
        problems.append(f"a checked crate can't be fully read: {gap}")
    if problems:
        fail("\n".join(problems))
    marks = [{(tuple(x) if kind == "dependencies" else x): mark for action, mark in ACTIONS for x in changes[kind][action]}
             for kind in ("modules", "dependencies")]
    graph = drawn(*marks)
    source_lines(root, graph, before, None)
    write_json(args.out, {"kind": KIND, "title": "Rust modules: planned", "base": ref, "commit": commit,
                          "snapshot": before["snapshot"], "analysis": before["analysis"], "crates": crates,
                          "changes": changes, **graph})
    print(args.out)


def proof(root, args):
    approved = read_json(args.source)
    head = committed_head(root)
    commit, _ = base_commit(root, args.base or approved["base"])
    path = beside(args.out, "proof", "before")
    before = saved_before(path, commit)
    if not before:
        with checkout_of(root, commit) as folder:
            before = snapshot(folder, commit, path)
    after = snapshot(root, head, beside(args.out, "proof", "after"))
    crates = approved["crates"]
    error = before["error"] or after["error"]
    if error:
        reason = f"extraction failed: {error}"
    elif before["analysis"] != after["analysis"]:
        reason = "the analysis settings differ from the plan's; plan again"
    else:
        reason = coverage_gap(before["graph"], crates) or coverage_gap(after["graph"], crates)
    graph = {"nodes": [], "edges": []}
    if not reason:
        graph = changed(before["graph"], after["graph"], approved["changes"], crates)
        source_lines(root, graph, before, after)
    write_json(args.out, {"kind": KIND, "title": "Rust modules: what changed", "commit": head,
                          "snapshot": after["snapshot"], "analysis": after["analysis"], "crates": crates,
                          "unchecked": [c for c in all_crates(after["graph"]) if c not in crates],
                          "patterns": PATTERNS, **({"unverified": reason} if reason else {}), **graph})
    print(args.out)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["plan", "proof"])
    parser.add_argument("source")
    parser.add_argument("out")
    parser.add_argument("--base")
    args = parser.parse_args(argv)
    root = code_index.checkout(".")
    if args.command == "plan":
        plan(root, args)
    else:
        proof(root, args)


if __name__ == "__main__":
    main(sys.argv[1:])
