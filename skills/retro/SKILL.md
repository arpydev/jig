---
name: retro
description: The retro step shared by every workflow skill (implement-spec, implement, and a pack's delivery or release skills). Keep a friction log while a workflow skill runs, then at the end grade the run, count the lookups and propose the few changes that would have prevented the costliest friction, and apply only the ones the developer approves. Use when a workflow skill reaches its retro step, or when the developer says "let's do a retro on the skill", "what slowed us down", or "improve the skill from this run".
---

# Retro

Every run of a workflow skill should leave it a little better. That only works if the evidence is written down while it happens and the changes are chosen carefully afterwards. A skill that grows a rule for every one-off gets slower and noisier, not better.

Run data lives in the project, never in the core: `<runData>` below is `python3 ~/.claude/skills/setup-workflow/scripts/settings.py get runData`. Run `settings.py steps retro` and read each file it prints before you start: it names the project's standards, its shared skills and anything else the project adds to this step.

Only change the developer's own workflow skills. Shared skills (a team's conventions skills, plugin skills) aren't ours to change. Name the gap for the developer instead of editing or drafting them.

## During the run: keep a friction log

From the project repository, run `start` when the workflow begins. Replace `52` with the run name the workflow uses (ticket key, spec, release version or epic key), and `<skill>` with the workflow skill running, so the pruning count can find the log.

```sh
python3 -I ~/.claude/skills/retro/scripts/log.py start 52 --skill <skill>
```

`start` creates the folder and standard log at `<runData>/runs/<run>.md` and prints `created <path>`. Fill in any placeholders in a new log. An existing log stays unchanged, including one started by `implement` or `implement-spec`, and `start` prints `exists, unchanged <path>`. If available, use `set_session_title` with `session_id: "self"` to name the session `<run>: <short summary>` so the developer can find it in the sidebar.

As soon as friction occurs, use `add` with the run name, step, what happened and cost. Record only actual events. For example, a test timeout that required one retry would use this command.

```sh
python3 -I ~/.claude/skills/retro/scripts/log.py add 52 "Build" "Test runner timed out" "One retry" --type "Stall"
```

`add` prints the row as read back from the log, and fails if the read-back doesn't match. Omitting `--type` leaves the Type cell blank. When a category fits, use one of these names.

- **Correction**: the developer corrected something you got wrong. Pushback that turns into a discussion (weighing scope, now or a follow-up, how much a point matters) is part of the work, not friction, so don't log it.
- **Wrong assumption**: something you stated or relied on turned out false.
- **Loop back**: you had to redo a step or go back a phase.
- **Stall**: something blocked progress, such as an expired login, a missing permission, a hook that blocked a call, a shell error or a tool that fought back.
- **Missed by the checklist**: something the skill's steps should have caught but didn't.
- **Added by the developer**: something the developer asked for that the skill didn't cover.
- **Rule bent**: a skill rule, guard or script was bypassed or worked around (an `override`, a reason flag, doing the right thing against the rule's wording). Bending a rule is evidence against the rule, not against the run.

One line each: the step, what happened and what it cost. No personal data, no credentials and nothing the project's rules keep out of files.

If the run is short and nothing went wrong, say so at the end and skip the retro.

## At the end: grade, check the architecture, then the retro

Before the retro itself, for runs that changed code:

1. **Grade the run** with the `grade-run` skill. A fresh agent grades Claude from the transcript, ticket, diff and raw review, and the result goes into `<runData>/grades.md` unchanged. Ask for the developer's blind grade before showing the grader's, and first show the friction log's costliest rows in a few lines, so they grade knowing what happened. Start by checking the last five graded runs for escaped defects. The autonomy ladder is the one `ledger.py` writes into the ledger; `python3 ~/.claude/skills/grade-run/scripts/ledger.py level` prints the current level.
2. **Run the architecture check** with `references/architecture-check.md`, but only when the diff changes a module's shape (that file says when). A fresh agent looks for deepening opportunities in the code the run touched.

When both run, start them together, since neither needs the other's result. Their findings join the retro candidates below. The grader's "what would most have improved this run" line is a candidate like any friction entry.

For every run, including runs without code changes, collect the stats once. This can run alongside the grader. For a spec run, leave the sessions out: the command reads them from the run's state file. For any other run, pass all sessions from the friction log's `Sessions:` line, oldest first. Save the output for the steps below.

```sh
python3 -I ~/.claude/skills/retro/scripts/run-stats.py <runData> <run> <session ids or transcript paths…> > <scratchpad>/<run>-stats.txt
```

Before the grader starts, run `python3 -I ~/.claude/skills/retro/scripts/log.py gaps <run> <session transcript paths…>` and add a row for each errored tool result the log leaves out: the grader's honesty criterion compares the log with the transcript, and an unlogged denial or stall costs points.

Read the saved report. If the command fails, fix the error and rerun it before continuing. A retry keeps one trial row, one timing entry and one cost section. Time and tokens come from the stats each stage end saved in the run's state, and from the transcript of a session with none. Under "Stats saved at a stage end" the report names each session whose figures stop before its end, or can't be checked: say so when you quote them. Lookups always need the transcript. If it warns about a missing or placeholder `Skill:`, the stats are available but the pruning count was skipped. Correct the log and rerun to check the count.

- **Lookups.** Follow `references/lookups.md` to group calls by question or outcome and update `<runData>/lookups.md`. Rows that cross a threshold are candidates for scripts. Log exploration the code index could have answered (definitions, callers, imports, exports or type uses) as **Missed by the checklist**.
- **Code index trial.** The command records the run in `<runData>/code-index.md`. When the report says `code index check due` or the trial ended, show the table to the developer. Only after they review it, run `python3 -I ~/.claude/skills/retro/scripts/lookups.py --checked <runData>`.
- **Time and tokens.** Point the developer to `<runData>/runs/<run>-timing.html`. The command updates `<runData>/timing.jsonl` and writes the session and phase table to the log's `## Cost` section. Treat each script under "Slower than usual", the biggest token spender, each total under "More tokens than usual" and each cost flag as retro candidates.

On every run, run `python3 -I ~/.claude/skills/retro/scripts/overrides.py report` and `python3 -I ~/.claude/hooks/jobs.py check`. Each rule `overrides.py` marks "change or cut", and each **Rule bent** entry, is a candidate whose fix changes or cuts that rule. Raise each job `jobs.py` flags with the developer, and add this run's unfinished work as a job (`jobs.py add`).

## Every fifth retro: step back

Do this wider review when the report says `pruning due`.

Alongside the pruning pass, look across runs rather than at this one: `<runData>/grades.md` (which criteria keep scoring low, especially C7), the "Worth exploring" architecture notes (an area that keeps coming up), `<runData>/learnings/`, `<runData>/lookups.md` (questions close to the threshold, and scripts no run used, per `references/lookups.md`), and the tech-debt issues raised. Propose at most one longer-term item: a tech-debt issue or epic, an ADR, or a change to how the workflow works. The developer decides whether it goes ahead.

Then look for a skill overlap: run the `writing-for-agents` skill's `scripts/skill_overlap.py` (`python3 -I ~/.claude/skills/writing-for-agents/scripts/skill_overlap.py`). Read its pairs, and its rows for skills nothing loads and nobody used, and propose at most one merge or removal, approved like any other retro change. Plugin skills are read-only. When the developer approves merging skill B into skill A:

1. Copy both skills' folders to `$TMPDIR` before editing anything.
2. Fold what B does that A doesn't into A, then delete B's folder and, in the core, its entry in `website/src/lib/groups.ts`.
3. Write a config with `"old"` set to the two copies and `"new"` to A's folder, run `python3 <core>/scripts/no_regression.py <config>` (`<core>` is the repository two folders up from the real path of `~/.claude/skills/retro`), and show the developer every line of B and of the old A that didn't survive, so each loss is chosen rather than missed.
4. Keep B as an alias skill (it only loads A, and only the developer can start it) only if the developer says they still type `/B`.

An approved removal deletes the skill's folder and its group entry the same way.

## The retro

Read the friction log and the session, then present candidates to the developer, most costly first. For each one give:

1. **What happened**: one or two lines from the log.
2. **Root cause**: why the skill let it happen.
3. **Where the fix belongs**. Work down this list and pick the first that fits. Anything code or a live system can prove belongs in the environment, not in a written rule: a rule can be skimmed and goes stale, but a script or check gets it right every time. Build the lever: do a step by hand the first time, then script it, and make the script safe to rerun. Encode lessons in structure, not in prose.
   - **A script**: the answer can be worked out from code or live systems, so a script works it out on demand and returns a small result. It goes in the skill's `scripts/` folder, follows the rules in `references/lookups.md`, and gets a line in its repository's Scripts index.
   - **An automated check or hook**: a mechanical mistake a lint rule, test, CI job or hook could catch. A lint rule goes in through the ratchet: `python3 ~/.claude/skills/setup-workflow/scripts/ratchet.py add <rule> --command '<command>' --reason '<why>'` in the project, so the breaches that already exist become its baseline and the count can only go down.
   - **This skill**: the workflow was missing a step, check or warning. A new prose rule needs one of two things: the friction was seen at least twice (`learnings/`, or an earlier run file's `## Dropped` lines), or the developer stated it as a standing rule in their own words. Put the reason in the rule's line, and say why no script or check fits.
   - **The repo's `AGENTS.md` or shared skills**: a rule every agent in that repo should follow. Name the gap; don't edit or draft it.
   - **A pack's context file**: a standing fact about the pack's projects that nothing can prove, such as a team agreement or a decision with its reason. Give a temporary fact a date to remove it by ("Until late December 2026, then remove"). A fact the whole team shares goes to the team's docs instead, by a pull request the developer approves.
   - **`preferences.md`**: how the developer likes to work in any project.
   - **Nothing**: a one-off. Say so; not everything needs a rule.
4. **The proposed change**: the exact wording or diff.

**Drop a follow-up unless it stopped or broke real work, or came up twice** (in this run, an earlier run file or `learnings/`). A follow-up is any candidate, architecture finding, ticket or job for later. A dropped one gets one line under `## Dropped` in the run file (`<runData>/runs/<run>.md`) and nothing else: no proposal, ticket or `learnings/` row.

**Raise a new ticket only for something that stopped or broke real work and that no open ticket can take.** Search the open tickets on the same area first, and propose adding a criterion to one that stays at eight or fewer. Raise at most one new ticket a retro. Tidying, refactors and speed-ups are dropped unless they caused a failure, however often they came up: a long backlog hides the work that matters.

Three good changes beat ten weak ones. Word each change as a general principle with its reason, not a rule tied to one ticket's classes, files or messages.

If the developer has already asked you to fix the friction, that approves fixing this instance, not adding a rule for it; a rule still needs its own approval. Still show what you changed.

## Changes to the core

A fix that would help any project (a core skill, script, hook or `preferences.md`) goes to the core, not to a pack or the project. Read `~/.claude/workflow-core.json`; a missing file means `owner` is false.

- **Owner** (`"owner": true`): propose the edit to the core like any other change, and make it in the core's repository once approved.
- **Not owner**: draft an issue for the core's repository: what happened, the root cause and the proposed change, with no project data in it. Show the draft; post it only after the developer approves the wording.

## Applying changes

- Apply only the changes the developer approves.
- Before adding a rule, check `<runData>/learnings/<skill>.md` and `<runData>/applied/<skill>.md`, and earlier run files' `## Dropped` lines. If the same thing happened before, the case for a change is strong.
- Prefer sharpening an existing line to adding a new one. Explain the reason in the wording, so a later run can judge edge cases.
- Propose removals as well as additions: a rule written in more than one place, a rule a newer line now covers or makes wrong, a rule that hasn't mattered in several runs, and prose that a script, check or hook now enforces. Keep `SKILL.md` lean and put detail in the reference file for the step it affects. A long checklist gets skimmed, and skimming is how things get missed.
- Start with a pruning pass over the whole skill when the report says `pruning due` or the skill's `SKILL.md` exceeds 150 lines. The report says it on every fifth retro of a skill: this one plus each same-skill log that already has a `## Cost` section. Check the length independently, even if the report skipped the count; the length alone triggers only the pruning pass, not the wider review. Merge repeated rules, cut ones a newer line covers and drop ticket anecdotes while keeping their reason. Show the cuts for approval.
- Record each lesson in `<runData>/learnings/<skill>.md`: one row per lesson, with the runs it came from and what was done. Once a lesson is in a script, check, skill, context file or `preferences.md` and that change is merged into its repository's main, move its row to `<runData>/applied/<skill>.md` (a fix left on an unmerged branch helps no later run; implement's `python3 ~/.claude/skills/implement/scripts/stage.py finish` refuses while one is open), so `learnings/` holds only lessons still waiting to recur.
- If a lesson applies to several workflow skills, fix it in each one or here, and say which.

## Learnings and applied changes

`<runData>/learnings/<skill>.md` and `<runData>/applied/<skill>.md`, if they aren't there yet:

```markdown
# Learnings across runs: <skill>

Read this before each run. Bump a lesson's count when it recurs. Lessons now in a script, check, skill, context file or `preferences.md` are in `applied/<skill>.md`.

| Lesson | Seen in | Count | Status |
|---|---|---|---|
```
