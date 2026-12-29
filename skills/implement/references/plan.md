# Plan

The plan is for the developer to read, check and approve. Show conclusions, each with its reason.

## Reuse how the repo already does it

Before planning anything new, find how the repo already does this kind of change (a role check, a flag, a status check) and reuse it. Put any drawback of the existing way to the developer as a question, rather than designing around it: a new layer for a small fix costs a review round.

## State, one line each

- **Branch base**: the branch you will cut from. Stacking on an open PR is fine; say so and why.
- **Test data**: what the verify phase needs seeded or set up so the change can be tested.
- **Ticket wording drift**: any ticket sentence that no longer matches the agreed understanding, with the new wording drafted for the developer.

## Must not change

A request to change one thing ("speed up checkout") is never permission to loosen what sits next to it ("drop address validation"). List the behaviours the change sits next to: validation, auth and role checks, conditional writes, flags and existing outcomes. For each, say how it will be proven unchanged:

- an existing test that must pass **unchanged**;
- a new negative test ("X still returns 400", "Y still isn't written");
- a check in the developer's own environment.

If the request implies loosening one of them, ask first. A change that relaxes a refusal also names what the refusal protected and how each is still covered: what it guarded is rarely all in its message.

## Accessibility

Every UI change is accessible by default. For each control or view the change adds or alters, the plan gets one row covering the four **accessibility checks**, each with the test that proves it:

- **Name**: an accessible name a screen reader reads (a dialog, icon button or image included).
- **Keyboard**: every action reachable and usable by keyboard, with a visible focus ring.
- **Focus**: where focus goes on open and returns on close.
- **Motion**: animation off under `prefers-reduced-motion`.

The component library leaves these to the caller, so check each one rather than assuming it.

## Callers of what changes

For each export the change touches (a function, type or schema), list its callers with the code index (the `ast` skill), not grep, including what is derived from it: a schema built with `.extend`, `.merge`, `.pick` or `.omit`, a subtype or a wrapper. Each caller gets a plan row or one line saying it was checked and needs nothing. A derived caller missed here surfaces only in review, as a fix and another deploy.

## The plan file

Write the plan to `<runData>/runs/<ticket>-plan.md` from this template, and update it when the developer agrees a change. The brief each later stage starts from is built from these headings, so keep them as they are; add others after them. The other sections above (branch base, test data, callers, accessibility) go in as rows of Changes or under headings of their own.

```markdown
# <ticket> plan

## Changes

| Change | Why |
|---|---|
| <one row per change, in build order> | <the criterion or reason> |

## Tests

- <criterion>: <the test that proves it>

## Must not change

- <a behaviour next to the change>: <how it is proven unchanged>
```

## Diagrams

When a `diagram` kind covers the change, draw the plan diagram with the plan: extract the current graph, write the graph you expect after the change (name in the plan table every node and edge the graph holds, so the build follows the same shape the check enforces), run `python3 ~/.claude/skills/implement-spec/scripts/drive.py diagram <ticket> plan <current.json> <expected.json>`, and show the drawing with the plan. It waits for the developer with the rest of the plan. Once the tests pass, extract the real graph and run `drive.py diagram <ticket> proof <current.json> <actual.json> --kind <kind>`. For a code kind, the proof takes the plan's labels and compares structure only. The `rust-modules` kind takes a list of changes and no extracted graphs: use the commands on [its page](../../diagram/kinds/rust-modules/references/rust-modules.md). A mismatch is a failing test at every autonomy level: fix the code, or agree a new plan diagram with the developer. All graph files go in `<runData>/runs/` (`python3 ~/.claude/skills/setup-workflow/scripts/settings.py get runData`), never in the repository. When no kind covers the change, follow `diagram`'s stop-and-ask.
