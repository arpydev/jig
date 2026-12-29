"""`drive.py diagram`: a run's plan and proof diagrams, drawn and compared."""
import importlib.util
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
SETTINGS = os.path.join(SKILLS, "setup-workflow", "scripts", "settings.py")
DIAGRAM = os.path.join(SKILLS, "diagram", "scripts")
RUST = os.path.join(SKILLS, "diagram", "kinds", "rust-modules", "scripts", "rust_modules.py")
RUST_KIND = "rust-modules"
CODE_KINDS = ("python-cli", "call-tree")
PR_BODY = os.path.join(os.path.dirname(HERE), "references", "pr-body.md")


def fail(msg, code=1):
    print(msg, file=sys.stderr)
    sys.exit(code)


def node(script, *args):
    spec = importlib.util.spec_from_file_location("settings", SETTINGS)
    settings = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(settings)
    return subprocess.run([settings.node_command(), os.path.join(DIAGRAM, script), *args],
                          capture_output=True, text=True)


def files(run, tid):
    prefix = f"{tid}-" if tid else ""
    return tuple(run.file(f"{prefix}{name}") for name in ("plan.json", "proof.json", "pr.md"))


def merge_graphs(before, after, out):
    os.makedirs(os.path.dirname(out), exist_ok=True)
    r = node("merge.mjs", before, after, out)
    if r.returncode:
        fail(r.stderr.strip(), 2)


def compare_graphs(plan, proof):
    r = node("compare.mjs", plan, proof)
    lines = r.stdout.strip().splitlines()
    if r.returncode not in (0, 1) or (r.returncode and not lines):
        fail(f"can't compare the diagrams: {r.stderr.strip()}", 2)
    return lines


def draw_page(graph, due, *plan):
    """Draw the graph as an HTML page beside it; return the line naming it. `due`: the developer must see it."""
    page = re.sub(r"\.json$", ".html", graph)
    r = node("render.mjs", graph, page, *plan)
    if r.returncode:
        return (f"can't draw the diagram page: {r.stderr.strip()}\nShow the developer its Mermaid instead: "
                f"`node {os.path.join(DIAGRAM, 'mermaid.mjs')} {graph}`")
    return f"Show the developer: {page}" if due else f"diagram page: {page}"


def read_graph(path):
    with open(path) as f:
        return json.load(f)


def write_pr_section(run, tid, kind, proof, pr):
    label = (f"#{tid}" if tid.isdigit() else tid) if tid else run.spec
    result = f"{label}: proof matches plan ({kind})"
    r = node("mermaid.mjs", proof)
    if r.returncode:
        fail(r.stderr.strip(), 2)
    with open(PR_BODY) as f:
        section = f.read().replace("{result}", result).replace("{mermaid}", r.stdout.strip())
    with open(pr, "w") as f:
        f.write(section)
    return f"{result}\nPR body section: {pr}"


def adopt_plan_labels(plan, proof):
    labels = {n["id"]: n["label"] for n in read_graph(plan)["nodes"] if "label" in n}
    graph = read_graph(proof)
    for n in graph["nodes"]:
        if n["id"] in labels:
            n["label"] = labels[n["id"]]
    return graph


def write_adopted_labels(plan, proof):
    if read_graph(proof).get("kind") in CODE_KINDS:
        graph = adopt_plan_labels(plan, proof)
        with open(proof, "w") as f:
            json.dump(graph, f, indent=2)


def rust_modules(run, ticket, command, source, out, base):
    """Run the rust-modules kind in the checkout its change is in: the ticket's worktree, a spec run's
    integration worktree, or else the repository the command was run from."""
    state = run.state or (run.load() if os.path.exists(run.state_path) else None)
    checkout, given = run.repo, base
    if ticket:
        checkout = ticket["worktree"] or fail("claim the ticket first: its diagram is read from its worktree")
        base = base or state["branch"]
    elif state:
        checkout, base = state["worktree"], base or state["base"]
    os.makedirs(os.path.dirname(out), exist_ok=True)
    named = base if command == "plan" else given
    extra = ["--base", named] if named else []
    r = subprocess.run([sys.executable, RUST, command, os.path.abspath(source), out, *extra],
                       cwd=checkout, capture_output=True, text=True)
    if r.returncode:
        fail(r.stderr.strip(), 2)


def cmd_diagram(run, args):
    t = None
    if args.ticket:
        run.load()
        t = run.ticket(args.ticket)
    if args.which == "plan":
        record_plan(run, t, args)
    else:
        record_proof(run, t, args)


def record_plan(run, t, args):
    plan, proof, pr = files(run, args.ticket)
    rust = args.kind == RUST_KIND
    if rust:
        rust_modules(run, t, "plan", args.first or fail("a rust-modules plan needs its changes file"), plan, args.base)
    else:
        merge_graphs(*both(args), plan)
    if os.path.exists(pr):
        os.remove(pr)
    print(f"plan diagram graph: {plan}\n{draw_page(plan, True)}")
    if not os.path.exists(proof):
        return
    if rust:
        rust_modules(run, t, "proof", plan, proof, None)
        print(draw_page(proof, False, plan))
    else:
        write_adopted_labels(plan, proof)
    lines = compare_graphs(plan, proof)
    if lines:
        print("The existing proof diagram doesn't match this plan:\n  " + "\n  ".join(lines))
        return
    print("The existing proof diagram matches this plan.\n"
          + write_pr_section(run, args.ticket, read_graph(proof).get("kind", "diagram"), proof, pr))
    if t and t["status"] == "issues":
        t["replannedAfter"] = t["report"]
        run.save()
        print(f"If the diagram was the ISSUES report's only issue, merge on this plan with "
              f"`~/.jig/bin/jig merge {run.spec} {args.ticket} --replanned`; otherwise start a fix agent.")


def record_proof(run, t, args):
    plan, proof, pr = files(run, args.ticket)
    kind = args.kind or fail("a proof needs --kind <kind>, for the PR's result line")
    if not os.path.exists(plan):
        fail(f"no plan diagram for this {'ticket' if args.ticket else 'run'}: "
             f"write one with `drive.py diagram {run.spec} plan`")
    if kind == RUST_KIND:
        rust_modules(run, t, "proof", plan, proof, args.base)
    else:
        merge_graphs(*both(args), proof)
        graph = {**(adopt_plan_labels(plan, proof) if kind in CODE_KINDS else read_graph(proof)), "kind": kind}
        with open(proof, "w") as f:
            json.dump(graph, f, indent=2)
    lines = compare_graphs(plan, proof)
    if lines:
        if os.path.exists(pr):
            os.remove(pr)
        print("Proof diagram does NOT match the plan diagram:\n  " + "\n  ".join(lines))
        print(draw_page(proof, True, plan))
        print("This stops the ticket like a failing test, at every autonomy level: fix the code, or agree a new "
              f"plan diagram with the developer and run `drive.py diagram {run.spec} plan` again.")
        sys.exit(1)
    print(write_pr_section(run, args.ticket, kind, proof, pr))
    print(draw_page(proof, False, plan))


def both(args):
    if not (args.first and args.second):
        fail("give both graph files: the current one, then the expected or the real one", 2)
    return args.first, args.second


def diagram_parser(sub):
    c = sub.add_parser("diagram")
    c.add_argument("spec")
    c.add_argument("which", choices=["plan", "proof"])
    for name in ("first", "second"):
        c.add_argument(name, nargs="?")
    for name in ("--ticket", "--kind", "--base"):
        c.add_argument(name)
