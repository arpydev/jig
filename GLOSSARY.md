# Glossary

Words for the workflow the core implements.

**Core**
The generic workflow skills, hooks, agents and scripts that work on any project. Installed once in `~/.claude/skills`. Holds no company facts. Its repository is called Jig.
_Avoid_: base skills, generic skills

**Pack**
A skill pack: one person's or one organisation's own skills, step files and hooks, kept in their own folder and added on top of the core. Custom skills always go in a pack. A pack skill can later move into the core.
_Avoid_: extension, profile, plugin

**Pack check**
A program in a pack that `jig check` runs on a project. It answers `pass`, `fail` or `needs developer`; Jig decides what that allows.
_Avoid_: validator, plugin check

**Finding**
One problem a reviewer reports. A Spec or Correctness finding is one numbered line under the report's `### Findings` heading, naming the acceptance criterion it breaks or "none".
_Avoid_: issue (a tracker ticket), defect

**Triage**
The saved answer to each finding of a run's review: `fixed` or `left`. A finding is left unless it was fixed, and one that breaks a criterion can be left only with a reason, which the pull request description repeats.
_Avoid_: verdicts, dismissal

**Saved event**
One thing a session of a run did, copied from its host's transcript into the run: a `message`, an `action`, its `result`, `started` (which session launched this one), `finished`, `failed` or a `gap` for what couldn't be read.
_Avoid_: log entry, trace, stats (the counts a stage end saves)

**Skill overlap**
Two skills that would trigger on the same request, or that do the same job. Found so that one can be merged into the other or removed.
_Avoid_: duplicate (a pack skill that reuses a core skill's name)

**Alias skill**
A skill that only loads another skill and that only the developer can start, kept so a familiar name still works, such as `grill-me`. Never counted as a skill overlap.
_Avoid_: wrapper, shortcut

**Grill**
An interview in rounds, run by the `grilling` skill, until nothing about a design or plan is silently assumed. Claude looks facts up itself and asks the developer only for decisions, each with a recommended answer. The first step of the loop.
_Avoid_: interview, Q&A

**Project settings**
The files that tell the core how one repository works: its tracker, checks, deploy and dev-test steps, where run data goes, and whether its glossary and ADRs are kept in the repository. In `.claude/workflow.json` or `.jig/workflow.json`.
_Avoid_: profile, config

**Claim**
Giving a ticket of a run its branch and worktree, so that no other session starts it. An interrupted claim leaves a record of what it was making, and the next try finishes it.
_Avoid_: reservation, assignment

**Driver**
The code that decides the order of a run's mechanical steps (branches, worktrees, checks, merges) and says when an agent is needed. Agents do only the work that needs judgement. The Rust driver, the `jig` program, decides claims, scheduling, reports, checks, merges, a ticket run's stage moves, status and briefs; Python (`drive.py` and `stage.py`) does the rest and hands those over to it.
_Avoid_: orchestrator

**Host**
The agent product a session runs in, such as Claude Code or Codex. It supplies the conversation, model and tools; Jig supplies the rules and the run's state.
_Avoid_: agent (any worker, subagents included), provider

**Host adapter**
The code that launches a session on one host and turns that host's events into Jig events. Workflow code never imports it.
_Avoid_: runner, launcher

**Jig event**
One line of what a launched session does, such as a message, an action or its result, in the same shape whichever host it came from.
_Avoid_: hook event (what Claude Code sends a hook), log line

**Launch record**
The file `jig launch`, `jig grill` and the other commands that open a workflow save before they start a host: the brief, the host, its session and the result. It is how a lost reply is found again without starting a second session.
_Avoid_: session log, run state

**Saved stats**
The tokens and timing of one session and its subagents, kept in the run's state when a stage ends. The retro reads them before any transcript; grading never does.
_Avoid_: metrics, telemetry

**Checkpoint**
A point in a run that waits for the developer's yes unless the autonomy level passes it. While a ticket run waits at one, its state says which phase would start, and whether the yes has been given.
_Avoid_: gate (the ledger's answer, go or wait, except in the command `jig gate`, which says whether a checkpoint waits), approval step

**Reply**
Words the developer sends to a session that has ended its turn and waits for them. It starts the next turn, and is never a yes to a checkpoint.
_Avoid_: answer (the general word), message (a saved event)

**Interjection**
Words the developer sends to a session while it works. The session reads them in the same turn, or straight after it.
_Avoid_: interrupt (nothing is stopped), reply

**Brief**
What a stage's session starts from, built by the driver from the run's saved state: the agreed criteria, the plan, what is done, the sections the stage needs, and the model's handoff of decisions and open questions.
_Avoid_: prompt, context dump

**Owner**
The host that holds a run: the only one that commits to its branch until the run is handed over. A handover passes the branch name, so the owner's work is always committed.
_Avoid_: assignee

**Free**
The session holding a ticket run lets go of it, mid-stage, so that a new session can adopt it. Only the holder can do it, it moves no phase and is never a yes to a checkpoint, and it can't be undone.
_Avoid_: release (a version of Jig), handoff (the file), handover (a change of host), takeover (the developer moving a run from a session that stopped)

**Autonomy level**
How many checkpoints a project's runs may pass without waiting for the developer, from 0 (every checkpoint waits) upwards. Recorded in each project's ledger and earned through graded runs.
_Avoid_: trust level, mode

**Verification skill**
A project's own `verify-<project>` skill: how to check that each feature works, with a feature map. Read instead of exploring the code again.
_Avoid_: test skill, dev-testing

**Feature map**
The part of a verification skill that lists, for each feature, where its code, routes and tests are and how to check it.
_Avoid_: index, code map

**Worker status**
The last word of every implementer's and worker's report: `PASS`, `ISSUES` or `BLOCKED`.
_Avoid_: result, outcome

**Step addition**
A pointer in the project settings that adds pack or project content to one step of the loop, such as the grilling questions or one project's deploy steps.
_Avoid_: extension, hook (a hook is a Claude Code hook), override

**Decision log**
The run's record of each decision made without asking the developer, one line each with what was decided and why. Kept at every autonomy level.
_Avoid_: audit log, friction log (the friction log records what slowed a run down)

**Teaching workspace**
One topic's folder in `~/.claude/teach/<topic>/`, where the `teach` skill keeps what the developer is learning: the mission, learning records, lessons and notes on how they like to be taught. Never inside a repository.
_Avoid_: knowledge bank, learner profile

**Diagram kind**
One sort of diagram, such as a status flow, a call tree or a dependency graph, defined by the script that reads it out of the code and any rules it is checked against.
_Avoid_: diagram type, template

**Task kind**
What sort of work a run does (feature, fix, refactor, docs or chore), proposed by the agent and confirmed by the developer, so runs can be compared.
_Avoid_: task type, category

**Effort**
How much of the workflow one ticket gets: low, medium or full. Proposed by the agent, confirmed by the developer, and tuned from the project's effort record.
_Avoid_: lite, size, tier, autonomy level (how many checkpoints pass without the developer)

**AST tool**
The parser a project uses to read one language's code as a syntax tree. Chosen by the developer for each language, never bundled by the core.
_Avoid_: parser plugin

**Code index**
A repository's stored definitions, callers, imports, exports and type uses, read from the syntax tree by its AST tool and refreshed from file hashes before every query. For Rust it also holds the module graph. Answers where code is, not what a feature means.
_Avoid_: semantic index, embeddings, vector search, feature map (the feature map maps features to code by hand)

**Plan diagram**
A diagram drawn at the start of a task showing the change Claude intends to make: the code as it is plus the planned edits. Kept only until the task ends.
_Avoid_: design diagram, expected diagram

**Proof diagram**
A diagram read out of the code at the end of a task and checked against the plan diagram, with the before and after merged so the change stands out. A difference from the plan diagram fails the check.
_Avoid_: evidence chart, diff diagram

**Track record**
The developer's own record across their work repositories, worked out from git, gh, the knowledge map and the grade ledger on each run, by the `track-record` skill. Kept in `~/.claude/report/` as a page and a CV-safe snapshot; the only hand-kept part is one impact line per PR.
_Avoid_: performance review, stats

**Enforced**
A guarantee the host blocks before the action happens even if the agent never calls Jig, shown by a probe: the stand-in hook logged a deny and the effect is absent. A model refusal without the hook firing is not enforced.
_Avoid_: guaranteed, blocked

**Advisory**
A guarantee that rests on instructions or driver checks the agent must choose to run, such as `stage.py`, unless a host hook calls it.
_Avoid_: soft, best-effort

**Unsupported**
A guarantee the host cannot give: the stand-in hook logged a deny or ask and the effect happened anyway, or the data Jig needs is not supplied.

**Unverified**
A guarantee no probe settled: the run failed, the hook never fired on the probed action, or the effect could not be told.

**Unverified proof**
A proof diagram of code that couldn't be read well enough to judge it. It blocks as a difference does and never counts as a match.

**Verify proof**
The commit verify ran on and where it branched from, saved when a ticket run asks to leave verify. The pull request and the retro are refused when a file the ticket changes has changed since, other than under `docs/` or a README. Not a proof diagram.

**Break table**
A table from `mutate.py`, one row per deliberate break, showing which tests went red. Proves each new test catches something real.
_Avoid_: mutation report
