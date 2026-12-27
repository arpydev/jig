# Handoff

The handoff carries what no file or command can show from one stage's session to the next: the decisions made and the questions still open. Everything else has its own home, and `S start` prints it all in one brief for the next session (`S` is `python3 ~/.claude/skills/implement/scripts/stage.py`):

- the acceptance criteria as agreed: `S criteria <ticket> <file>`, run again when they change;
- the plan: `<runData>/runs/<ticket>-plan.md`, from the template in [plan.md](plan.md);
- what is done: `S done <ticket> "<layer or criterion, and the commands that passed>"`, one line at a time;
- what wasn't tested: `<runData>/runs/<ticket>-verify.md`, from the template in [verify.md](verify.md);
- the branch, the worktree and the next phase's reference: the run's state and this skill.

In a run from before these had their own homes, the last handoff may hold the only copy of the criteria, the plan and what is done: save them first.

Write it to `<runData>/runs/<ticket>-handoff.md`, overwriting the last one, before `jig advance` (or its `--reopen`) ends the session: both refuse until it passes. `jig advance <ticket> --check` requires the next phase on the first line, exactly the two sections below, at most 2 KB and, at a stage end, a file newer than the last stage's handoff. It also refuses while the criteria, the plan or the work done isn't saved.

To hand a run to a new session mid-stage, the first line names the current phase; `jig free <ticket>` refuses until the file passes the same check.

Name files and sections rather than pasting them.

```markdown
# <ticket> handoff: next is <phase>

## Decisions

- <what was decided and why, where the plan doesn't say; the next step, if it isn't the plan's next row>

## Open questions

- <a question for the developer, or "None.">
```
