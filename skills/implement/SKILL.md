---
name: implement
description: "Carry one ticket through grill, plan, build, review, deploy, verify and retro, with a checkpoint after each phase. Use when the developer hands over one ticket (\"let's do this ticket\", \"plan this ticket\", \"take this ticket end to end\") or a single piece of work to build."
---

<!-- From mattpocock/skills by way of another project (MIT, see ../../LICENSE-mattpocock-skills). It arrived already changed, so there is no upstream/ snapshot. -->

Carry one ticket from "here's the ticket" to "ready for a PR", with the developer in charge the whole way. This is the single path for one ticket: a project's or pack's additions for each phase run here. A spec with several tickets goes through `/implement-spec` instead.

Settings come from `python3 ~/.claude/skills/setup-workflow/scripts/settings.py` (called `settings.py` below). Checkpoints come from `python3 ~/.claude/skills/grade-run/scripts/ledger.py gate <checkpoint>` (called `gate` below): `go` carries on and reports, `wait` stops for the developer.

In Codex, run `python3 -I <Jig checkout>/scripts/codex_guard.py gate <checkpoint>` from the project. It consults the same ledger. Only a passing layer may continue on `go`. A `wait` stops for the developer. The guard allows `S about <ticket> <kind> '<title>'`, `S criteria <ticket> <file>` and `S done` from the run's own worktree; the title, file name and text may hold only letters, digits, spaces and `. / _ -`. It denies `--oversized`: the developer runs that command. Hand review, integration merges, PR work and grading to Claude. Check hook delivery in a fresh session before relying on it. Keep unattended automation blocked. Only use a read-only Desktop worker under explicit developer supervision with trusted hooks and a one-use grant.

## Start

1. Fetch the ticket once, the way `settings.py get tracker.tickets` says, and state its title. If the reference is ambiguous, ask. Work the developer describes without a ticket skips the fetch; name the run after it in a few words.
2. Pick the effort, unless the ticket already has a run: a run is always full. Read the ticket and the code it touches, then follow [references/effort.md](references/effort.md) to propose **low**, **medium** or **full** with a one-line reason. Low and medium run from that file instead of the rest of this skill. Full carries on below once the developer agrees.
3. Call the Skill tool with `retro` and start its friction log for the run `<ticket>`.
4. Track the phases below as the task list, so the developer sees where things stand.

## Phases

Each phase starts with `settings.py steps <phase>`: read each file it prints and load each `skill:<name>`. They are this project's rules for that phase, and they win over this skill where they disagree. Where a phase calls a skill that runs its own additions (`grilling`, `review-change`, `retro`), that skill does it. Read a phase's reference file when the phase starts, not before.

| Phase | Work | Read | Checkpoint |
|---|---|---|---|
| grill | Call the Skill tool with `grilling` on the ticket; find a component's callers, renderers and covering tests with the code index (the `ast` skill) before grepping; its knowledge check is `S knowledge <ticket> <paths>`, and `jig advance` refuses to leave the grill without it. The shared understanding names the kind of task you propose and a one-line title. Once the developer confirms it, record both (`S about <ticket> <kind> '<title>'`; a kind off the list is refused with the list, and `jig advance` refuses to leave the grill without one), then save the acceptance criteria as agreed (`S criteria <ticket> <file>`, marking any drift from the ticket's wording), then run `settings.py steps spec` and apply its additions before the plan. | | `gate grill`: always waits for the developer to confirm the understanding |
| plan | Write the plan file from its template, and its diagram. | [references/plan.md](references/plan.md) | `gate plan`: always waits; only an explicit "go ahead" approves it, a question doesn't |
| build | Build layer by layer, test-first; `S done <ticket> "<layer, and what passed>"` after each. | [references/build.md](references/build.md) | `gate layer` after each layer; the proof diagram matches before review |
| review | Fresh review, then the triage check. | [references/review.md](references/review.md) | Always waits: the developer picks which findings to fix now, and every finding is triaged |
| deploy | Deploy as the step additions say, to the developer's own environment. Any other environment is `gate outward` first. | | Say what you will deploy and where before deploying; `gate outward` outside the developer's own environment |
| verify | Prove each acceptance criterion in the developer's own environment, then open the pull request. | [references/verify.md](references/verify.md) | Always waits: evidence per acceptance criterion reported, with what wasn't tested; opening the PR is `gate outward` |
| retro | Runs last, after sign-off: `jig advance <ticket> retro` refuses until the branch has an open PR and, when the project sets `signedOff`, the ticket is signed off. Finish the `retro` skill's steps for the run, add its row to the effort record ([references/effort.md](references/effort.md), Tuning), then `S finish <ticket>`, which refuses while a retro branch this run created in the core or a pack is unmerged. Each refusal names its reason flag; use one only when the developer says so. | | Always waits: each proposed change shown; apply only approved ones |

A phase with no step additions and nothing to do (deploy in a repo with nothing to deploy) is skipped with one line saying so.

Phases loop: a review finding the developer accepts goes back to build, then re-runs the checks and review. A bug found at verify is fixed there, as [verify.md](references/verify.md) says. A scope change agreed after a later stage (new behaviour, not a review fix) is `jig advance <ticket> <phase> --reopen`: it ends this session, so it runs in fresh sessions from that phase on. Reopen at build for new behaviour, so it gets a fresh review: a reopen at deploy or verify keeps the saved one.

Commit and push only when the developer asks; a push or a tracker write is `gate outward`.

## One session per stage

Each stage runs in its own fresh session, so no session's context grows too large: A is grill and plan, B is build, C is review, D is deploy, verify and retro. `S` is `python3 ~/.claude/skills/implement/scripts/stage.py` and `jig` is `~/.jig/bin/jig` (not on the PATH), both run from the repository.

- **Model per stage:** pass it as `model` when starting the session (`advance` prints it). A, C and D (grill, plan, review, deploy, verify, retro) run on Opus; B (build, apply) on Sonnet. Side sessions that only build or apply start with the Atlassian, Data, Meetings and Docs connectors off and no skills beyond the ticket's, since the connectors' tools and the skills list are re-read every turn.
- **Few sessions:** two or three build sessions at most, not one per layer; each new session pays the baseline context again. A subagent is a fresh `worker` with a short brief, never a fork.
- **Every session, first:** `S start <ticket>`. In a resumed run it prints the brief to work from: the criteria, the plan, what is done, the sections and reference the stage needs, and the handoff. Open another file only when the brief isn't enough. Until a session has joined a run, the `run-guard` hook denies code changes, commits and a grill on a ticket in a workflow repository; the developer typing `adhoc` lifts it for ad hoc work. If `start` says an earlier session hasn't ended, tell the developer; only they can type `override take-over <reason>`.
- **No `jig` program:** `S start` stops with how to install it when it is missing or too old. Show the developer that message and stop; don't work around it by reading or editing the run's files.
- **A brief over its size limit** is refused with its largest sources named: shorten them. `--oversized` accepts it, only when the developer says so.
- **At each checkpoint the developer approves:** `jig advance <ticket> <next phase> --approved`. `--approved` records their yes, so never pass it before they give one; a finished handoff isn't one. Where `gate` says `go`, run it without `--approved`. Within a stage, or looping back, carry on. Moving forward into a new stage ends this session, so write the handoff from [references/handoff.md](references/handoff.md) first: `advance` refuses until it passes for the new phase, so a blocked write shows while this session can still act. Then offer a fresh session (never a fork) with the brief `advance` prints. Start it with the args `advance` prints (fresh context and the stage's model), in a new app worktree, never `use_worktree: false` or `cwd`: under WSL the app gives a session started in an existing worktree no trust attestation, so it prompts. Its first `start` adopts the run into that worktree (the old worktree is detached; both must be clean). From then on the `stage-guard` hook blocks every other tool in this session, so run each `jig advance` as a command on its own.
- **Or carry the run on from here:** when `jig` opened this session or gave it its instructions, follow those instead of offering a session. Otherwise, when the developer wants no session to start, `jig implement <ticket>` runs the next stage in the background and prints its report and what it needs. Pass on their yes with `--approved <phase>` and any other answer with `--say`, never one of your own.
- **A new session within a stage** (a context nudge, or a ticket handed on mid-phase): commit, overwrite the handoff with its first line naming the current phase, then run `jig free <ticket>`, and only then offer the fresh session with the brief it prints. Freeing lets the new session adopt the run with nothing typed. It moves no phase, is never a yes and can't be undone: from then on this session only writes the handoff and offers or (`jig implement <ticket>`, with no answer passed on) starts the next one, which does any push or pull request. When `jig` opened this session, end the turn after freeing; `jig` opens the successor.
- `S stay <ticket>` keeps this session for the rest of the run. Run it only when the developer says, in their own words, to stay. An agreed run-through is those words, so run it when they agree; without it each context nudge ends the session.
- Treat a `context-guard` nudge as the session's end: finish the step and write the handoff, then `jig advance` when the phase is done, or `jig free` when it isn't, and offer the fresh session.

## Checkpoint report

Every checkpoint report is a glance: at most 150 words, fragments, scannable in seconds.

1. One status line: phase, what passed, what is committed.
2. At most five one-line changes or findings.
3. The one decision the developer owns, last.

Tables, evidence, break tables and long lists go in a run file (`<runData>/runs/<ticket>-<phase>.md`), attached to the report (`SendUserFile` where the host has it), since a link into the run folder may not open. The wrap-up recap already says where things stand, so the report adds only what the recap leaves out. The `brevity-guard` hook flags a closing message over 150 words on the next turn.

## Throughout

- Facts you can look up are your job; decisions are the developer's. Read the code before asking.
- Claim a cause only once you have traced it. For a bug raised from an alert, count the alert's production chain (the pack's count-only log script) before the grill agrees the cause, since code reading alone can fix the wrong case.
- Say what isn't verified.
- When a finding of yours was wrong, correct it openly.
- A skill rule is a default, not a reason to skip the right fix: when one blocks it, say so and ask. A guard's deny names `override <guard>`, which only the developer can type; log the bend as **Rule bent** in the friction log.
