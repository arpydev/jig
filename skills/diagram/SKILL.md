---
name: diagram
description: Draw a graph file as a diagram, check a proof diagram against its plan diagram, or write a graph as Mermaid for a pull request. Use when a task needs a plan or proof diagram, or the developer asks to see a change as a diagram.
---

# Diagram

A diagram kind's extractor reads the code and writes a graph file ([format](references/graph-file.md)). The scripts below draw and check any graph file, whatever its kind.

Install once with `pnpm install --prod --dir ~/.claude/skills/diagram`. Only drawing needs it.

## Kinds

Each kind adds a line here: what it draws and the command that extracts its graph file.

- **Status flow** ([how to use it](kinds/status-flow/references/status-flow.md)): a TypeScript state machine's states and transitions, checked against a rules file. Extract with `node ~/.claude/skills/diagram/kinds/status-flow/scripts/extract.mjs <file.ts> --states <type>`.
- **Call tree** ([how to use it](kinds/call-tree/references/call-tree.md)): every function one TypeScript function reaches across files, and every component one React component renders, with a package's functions and components as leaves. Extract with `node ~/.claude/skills/diagram/kinds/call-tree/scripts/extract.mjs <file.ts> --function <name>`.
- **Python CLI** ([how to use it](kinds/python-cli/references/python-cli.md)): a Python script's direct local calls from `main`, with its file operations. Extract with `python3 ~/.claude/skills/diagram/kinds/python-cli/scripts/extract.py <file.py>`.
- **Rust modules** ([how to use it](kinds/rust-modules/references/rust-modules.md)): the modules and module dependencies a Rust change adds and removes, planned as a list of changes rather than two extracted graphs.

## Scripts

- **Draw**: `node ~/.claude/skills/diagram/scripts/render.mjs <graph.json> <out.html>` writes one self-contained HTML page with the diagram and the list of differences under it. Put it in front of the developer with SendUserFile (`display: "render"`): the app's file pane opens only the session's folders, so a bare path to a page elsewhere never shows. Without that tool, paste the Mermaid block (below) in chat.
- **Check**: `node ~/.claude/skills/diagram/scripts/compare.mjs <plan.json> <proof.json>` exits 0 when the proof graph matches the plan graph, and 1 with one line per missing, extra or changed group, node or edge. For a proof graph of kind `python-cli` or `call-tree` it checks structure only: labels are ignored, extra helper nodes and edges that touch one are allowed, and a planned edge passes when the proof reaches it through unplanned helpers only, because test-first builds split helpers a plan graph can't foresee. An added planned edge needs a new call on that path, a planned call rerouted that way may show as removed, and one helper can satisfy every planned edge out of a node, so coupling routed through a helper is not flagged. A missing planned node, an unplanned React component, a planned edge with no such path, or a new edge between two planned nodes still fails. A `rust-modules` proof passes only when the checked crates changed exactly as planned, and never when it is unverified.
- **Merge**: `node ~/.claude/skills/diagram/scripts/merge.mjs <before.json> <after.json> <out.json>` writes one graph with what after adds marked `added` and what it drops marked `removed`. The plan graph is the current and expected graphs merged; the proof graph is the current and real graphs merged.
- **Pull request**: `node ~/.claude/skills/diagram/scripts/mermaid.mjs <graph.json>` prints a Mermaid block to paste into the body, which GitHub draws.

Every script exits 2 and names the problem when a graph file doesn't hold together.

## When no kind covers the change

Stop and tell the developer "No diagram kind covers this change". Suggest the kind that would: what it would read, and which AST tool it needs (the `ast` skill finds or picks one). Then offer three choices and wait for the developer's pick:

1. Add the kind first (the usual choice).
2. Hand-draw the graph file once, with the title "hand-drawn, not extracted".
3. Go without a diagram.
