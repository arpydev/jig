# Handoff

The handoff carries a run from one stage's session to the next. It replaces the conversation, so keep what the next stage needs, not how you got there. Write it to `<runData>/runs/<ticket>-handoff.md`, overwriting the last one, so it stays short.

Write it before `python3 ~/.claude/skills/implement/scripts/stage.py advance` (or `reopen`) ends the session: both refuse until it passes. `stage.py check` takes the headings from the template below, and requires the next phase on the first line, a size under 6 KB and, at a stage end, a file newer than the last stage's handoff.

List file paths and section names, not pasted content: the next session reads only the sections it needs. The brief that starts the next session names its model and connectors as in the `implement` skill's "Model per stage" line.

```markdown
# <ticket> handoff: next is <phase>

Branch: <branch> on <base>   Deployed: <where and when / not yet>

## Read first
<the next phase's reference file, as `stage.py advance` names it>

## Agreed understanding
<a few lines: the acceptance criteria as agreed, ticket wording drift marked>

## Plan
<the approved plan's change table>

## Done so far
<per layer or acceptance criterion, with the commands that passed>

## Next
<the next step, and any open question for the developer>
```
