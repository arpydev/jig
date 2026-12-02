# Handoff

The handoff carries a run from one stage's session to the next. It replaces the conversation, so keep what the next stage needs, not how you got there. Write it to `<runData>/runs/<ticket>-handoff.md`, overwriting the last one, so it stays short.

`stage.py check` takes the headings from the template below, and requires the next phase on the first line and a size under 6 KB.

```markdown
# <ticket> handoff: next is <phase>

Branch: <branch> on <base>   Deployed: <where and when / not yet>

## Read first
<the next phase's reference file, as `stage.py advance` printed it>

## Agreed understanding
<a few lines: the acceptance criteria as agreed, ticket wording drift marked>

## Plan
<the approved plan's change table>

## Done so far
<per layer or acceptance criterion, with the commands that passed>

## Next
<the next step, and any open question for the developer>
```
