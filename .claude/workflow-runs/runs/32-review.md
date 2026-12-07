# 32: review of claude/32 against 1b2e84b

Raw reports from the three review-change sub-agents, saved word for word before triage. (The harness had turned `<` into `<\` inside two reports; restored here.)

## Standards

Standards review of 39f3a69. I read the diff, `timing.py` in full and the codebase-design sections. I did not run any tests.

**(a) Documented-standard breaches**

No hard violations found. Two judgement-level notes against `skills/codebase-design/SKILL.md`, "Code that explains itself":
- "Don't write docs that repeat the code" is only partly met. The 50% flag threshold is `FLAG_RATIO = 1.5`, yet "50% or more above" and "last five" are written out in the `timing.py` module docstring, the `flags` docstring, the `summary` line and `retro/SKILL.md`. Four prose copies can drift from `FLAG_RATIO` and `HISTORY`. One or two would do.
- The `timing.py` module docstring (about 20 lines) restates behaviour that the function names and the tests already carry. The one `# why:` comment (the `COLOURS` slot) fits the standard.

The README row, the `verify-jig` row and the `implement-spec` step 8 exclusion of `-timing.html` all look consistent with the existing patterns.

**(b) Smells and usefulness checks (all judgement calls)**

- **Duplicated Code.**
  - `analyse` totals calls and seconds per label (`found_scripts.setdefault(... {"calls": 0, "seconds": 0.0})`), and `slowest()` does the same over `totals.setdefault(c["label"], [0, 0.0])`. One shared helper would serve both.
  - The `"<task-notification>"` test appears in two places: `lookups.scan` (`if "<task-notification>" in text`) and `timing.agent_calls` (`value.startswith("<task-notification>")`). Neither names the idea. A named constant or predicate would.
  - `swimlanes` computes the x-scale twice, once as the `x` lambda and once as `px` in the tick loop.
- **Primitive Obsession / Data Clumps.**
  - `lookups.scan` events are bare tuples `(kind, value, at)`, and the meaning of `value` changes with `kind`.
  - `spend` gained three string-keyed maps, including `"task ids"` (a key with a space). Another option is to extend the existing `calls`/`results` records.
  - `parallel_tests.py` grows the result tuple to five positions and reads it as `r[0]` and `r[4]`. A named tuple, or at least named unpacking, would remove that.
- **Mysterious Name.**
  - `line` and `lines` are timing records, not text. `record`, `line_for` and `flags` all use them.
  - `STEP = lookups.SUBCOMMAND` is an alias defined after `step_of`, which uses it.
  - Single-letter `a`, `c` and `r` are used throughout.
  - In `lookups.explore`, `[name for name, _ in scripts_in(...)]` shadows the later `name, tool_input = calls[value]`.
- **Speculative Generality.**
  - `legend(with_background=True)` is never called with `False`.
  - `clipped_seconds` builds a `"seconds"` key on its parts only so `busy_seconds` can read it.
- **Feature Envy / Middle Man.** I saw nothing worth flagging. `flags` calls `median(past)` twice, a minor point.
- **Divergent Change.** `timing.py` (461 lines) mixes transcript analysis, jsonl persistence, flagging and about 150 lines of HTML/SVG/CSS. Consider splitting rendering into its own module, as `lookups.py` and `trial.py` are separate.
- **Nobody asked for it.** The "five slowest modules" change to `setup-workflow/scripts/parallel_tests.py`, with its test and the edit to the existing `FAILED:` assertion, is outside the timeline feature. It also touches `tests/test_drive.py` and `tests/test_trial.py`. Confirm that ticket #32 asks for these.
- **Tautological tests.** `test_timing.py` names its tests by behaviour. I found nothing clearly tautological, though I only skimmed it.

PASS

## Spec

I read the issue, the full diff and `timing.py`. I ran nothing, so none of this is tested. Every acceptance criterion has some implementation. The findings are below.

**(a) Missing or partial**
- "It prints the top five slow spots by total time." `slowest()` counts every interval, so the "model" and "developer" lane labels, and background calls, will usually take the top five. The output then names no script or tool. It is arguably what the spec says, but it is unlikely to be what was meant. Please confirm which.
- "Load the `dataviz` skill before writing the chart code." I can't tell from the diff whether this happened. The `# why:` colour comment suggests it did.
- "Labels show only a tool name, a script and subcommand, or a file's base name." No label shows a file's base name. `label_of` gives only a tool name or a script and subcommand. This is a partial gap, but it is safe.
- "a bar per call" in the swimlane. The swimlane also draws model and developer intervals as bars, not just calls. That is a reasonable reading of "coloured by lane", but it goes beyond "a bar per call".

**(b) Not asked for**
- `.claude/skills/verify-jig/SKILL.md` has a changed table row. It is outside the "Likely to touch" list, though it is small and sensible.
- `skill_of()` reads a `Skill:` line from `<runData>/runs/<run>.md`. The spec doesn't say where the skill field comes from, so this source is an invention, and it gives `""` when the file is missing.
- The page has dark-mode CSS, collapsible "Table view" tables and summary tiles. The spec doesn't ask for any of these.
- `lookups.py` gets a `SUBCOMMAND` regex filter. The spec says "the first word after the script that isn't a flag". Words that don't look like a subcommand now give `None`.
- The retro and implement-spec text tests went into `tests/test_trial.py` and `tests/test_drive.py`. The spec points to "the existing retro and implement-spec tests". That may fit, but it is worth a glance.
- The `test_parallel_tests.py` change to the `FAILED:` assertion was needed because of the new summary text. This is acceptable.

**(c) Implemented but possibly wrong**
- "the first word after the script that isn't a flag". A flag that takes a value, such as `drive.py --run abc checks`, makes `abc` the first non-flag word. The regex then lets any lowercase word through as a label. A lowercase positional argument can therefore end up in a label, which breaks "No label contains command text".
- "model (time between a tool result and the next tool call)". Intervals are summed per call for the lane totals but unioned for the total. Parallel calls, and an Agent call that waits for its subagent, are double-counted in the lane minutes. The sum of the lanes can then exceed the total minutes.
- "Rerunning for the same run replaces its line." This works, and the line is replaced in place.
- "(first word...) median over the last five runs". `flags()` takes the last five runs by file order, not by date. That is fine while lines are only appended.
- `step_of` uses `command.split("done", 1)`. A path or spec containing "done" earlier in the command would be split in the wrong place.
- Phases use each call's `end` as the cut. When a run has no `done` calls, the first window starts at `None`, so time before the first developer message is clipped correctly.
- Scripts that ran in the background are counted in the script totals and in `timing.jsonl`, but not in the lane totals. This is inconsistent.

`lookups.py` output looks unchanged: `explore` unpacks the new event tuples, and `test_lookups.py` is not in the diff.

## Correctness

## Correctness review: #32 (commit 39f3a69)

The tests pass: `test_lookups`, `test_trial`, `test_timing`, `test_parallel_tests` (43 tests) and `test_drive.SkillStepsTest`. `test_lookups.py` is unchanged, and `lookups.py`'s output path is kept, because `explore()` skips the new event kinds. Most of the findings below come from real Claude Code transcripts: I checked the shape of several local ones by counting their structure only, without reading or printing any content. Each finding has a runnable repro.

### Findings

**1. Major (ours): background calls whose notification arrives mid-turn are timed to the launch acknowledgement, not to the notification.**
- **Where:** `skills/retro/scripts/lookups.py:275-280` (scan only looks for `<task-notification>` in `type == "user"` entries) and `timing.py:80-83`.
- **Cause:** In real transcripts, a notification that arrives while the agent is busy is not written as a user message. It is written as a `type: "attachment"` entry, with `attachment.type == "queued_command"` and `attachment.prompt` starting with `<task-notification>`, alongside `queue-operation` enqueue/remove entries. In 3 of the 6 recent transcripts that had notifications, there was no user-message notification at all.
- **Repro:** background `drive.py checks` launched at 00:50, acknowledged at 00:51, notified by an attachment at 03:00. It comes out as `script drive.py checks 1.0 True` instead of about 130 s.
- **Effect:** the background script timings, the "Slower than usual" flags and the phase totals are all wrong for the commonest implement-spec pattern. The background fixtures only cover the user-message form.
- **Fix:** also read `attachment` entries whose `attachment.prompt` contains `<task-notification>`, and add a fixture for that form.

**2. Major (ours): the model lane misses most model time.**
- **Where:** `lookups.py:283-292` (`"reply"` event per assistant entry with no tool_use) and `timing.py:70`.
- **Cause:** Claude Code writes one JSONL line per content block. In a real transcript, 50 of 77 message ids had 2 to 4 entries (thinking, text, tool_use as separate lines). `scan` turns a thinking-only or text-only entry into a `"reply"` event. `agent_calls` ends the model interval at the first `reply`, and opens no interval from `reply` to the following `call`, because `prev[0]` is `"reply"`.
- **Repro:** result at 00:00, thinking at 00:02, text at 00:05, Write tool_use at 00:40. Model time is 2 s instead of 40 s; the time spent generating the Write's content is lost entirely.
- **Fix:** group entries by `message.id` (a "reply" only when the whole message has no tool_use), or let model time run from the result to the last entry before the next result. Add a fixture with split blocks.

**3. Medium (ours): `step_of` takes the last plain word of the whole command, so phase names are wrong whenever the done call is chained or piped.**
- **Where:** `timing.py:57-60`.
- **Repro, run against the script:**
  - `drive.py done 32 review 2>&1 | tail -3` gives `tail`
  - `... && echo ok` gives `ok`
  - `...; git status` gives `status`
- **Fix:** take the `drive.py` segment through `SEGMENT_SPLIT`, then the second positional after `done` (`done <spec> <step>`, `drive.py:825-827`). Add a test with a pipe.

**4. Medium (ours): `label_of` uses only the first script in a command (`timing.py:41-43`).**
- **Repro:** `python3 drive.py checks 32 && python3 drive.py done 32 tickets` is labelled `drive.py checks`, so the `done` mark is never seen and that phase boundary disappears.
- **Effect:** the call's time also goes wholly to the first script.
- **Fix:** at least detect a `done` mark in any segment, or label by the last script.

**5. Medium (ours): lane minutes count a foreground subagent twice.**
- **Where:** `timing.py:171`.
- **Cause:** A foreground `Agent` call is a `tool` interval covering the whole subagent run, and the subagent's own model, script and tool intervals are added to the lanes as well.
- **Effect:** In the fixture, `tool` includes Agent 60 s while `script` includes the subagent's 30 s merge inside it. The lanes add up to more than `minutes`, and the trend lines per lane are inflated by however many subagents ran.
- **Related:** `Agent` and `model` will nearly always top "Slowest" (`timing.py:262-269`; the test even expects `Agent` first). That crowds out the scripts the retro is meant to surface.
- **Fix:** leave foreground `Agent` calls (the ones linked to a subagent through `.meta.json`) out of the lane totals and the top five. The issue's rule for background Agent calls ("isn't also counted against the agent that waited") suggests the same intent.

**6. Low (ours): a privacy gap in the subcommand label.**
- **Where:** `lookups.py:143,157`.
- **Cause:** `SUBCOMMAND` accepts any lowercase word up to 24 characters. A positional argument that isn't a subcommand still becomes a label.
- **Repro:** `knowledge.py password hunter2` gives `('knowledge.py', 'password')`. A branch name, slug or person's name in that position would show on the page and in `timing.jsonl`.
- **Note:** the acceptance criterion's test uses a mixed-case secret, so it doesn't catch this.
- **Fix:** keep the subcommand only for scripts that have subcommands (for example, read each script's argparse `add_parser` names, or keep a small known list).

**7. Low (ours): a notification in a later session file is not matched.**
- **Where:** `timing.py:66`.
- **Cause:** `agent_calls` scans each transcript on its own, so a background call launched before a resume and notified in the next session file is never matched. It falls back to the acknowledgement time.

**8. Low (ours): `record()` drops or crashes on unusual lines in `timing.jsonl`.**
- **Where:** `timing.py:217-239`.
- A line that isn't JSON is silently dropped from `timing.jsonl` on rewrite. Data is lost with no log.
- A valid JSON line that isn't an object (for example `5`) crashes on `old.get`.
- The rewrite isn't atomic: an interruption mid-write can truncate the history.
- In `flags()` (`timing.py:253-255`), an old line whose script entry lacks `"seconds"` raises `KeyError`.

**9. Low (existing, now relied on): `scan` treats some non-developer user messages as developer messages.**
- **Which messages:** user messages without `isMeta`, such as `<local-command-stdout>`, slash-command echoes, interrupt markers and compaction summaries.
- **Effect in timing.py:** these now create `developer` lane intervals and phase cuts in runs without the driver.

### Weakened safeguards
- **`tests/test_parallel_tests.py:50`:** the assertion is narrowed to the text before ` (`. This is justified, because the summary now legitimately lists passing modules under "slowest". No other check or test was loosened.
- **`lookups.py`:** `isMeta` filtering and the result-size accounting are unchanged.

### Test gaps
- No fixture for any of these: notifications delivered as `attachment` entries (1), split thinking/text/tool_use entries (2), a piped or chained `drive.py done` (3, 4), or a background `Agent` call matched through `agentId:` (the `TASK_ID` `agentId` branch is untested).
- The page and record tests would stay green with findings 1 and 2 present, because the fixtures use one block per entry and user-message notifications only.
- The threshold test is sound: it puts values on both sides of 1.5× and would also go red if the five-run window were dropped.

ISSUES
