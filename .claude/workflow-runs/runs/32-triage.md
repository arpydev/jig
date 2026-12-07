# 32: review triage (what the review-fix implementer fixes)

The raw review is `/Volumes/Development/personal/jig/.claude/workflow-runs/runs/32-review.md`. Finding ids below (C1 = Correctness 1, S = Standards, Sp = Spec, R = real-run check) point into it. Every item under "Fix" is confirmed against the code; C1 and C2 were also confirmed on a real transcript (2 notifications came as `attachment` entries; 39 of 70 assistant messages were split over several lines).

## Fix

| # | Finding | What done looks like |
|---|---|---|
| F1 | C1: a task notification written as a `type: "attachment"` entry (`attachment.prompt` holds `<task-notification>`) is missed | `scan` records notifications from both forms; one named predicate for "is a task notification" shared by `lookups.py` and `timing.py` (S: duplicated test); fixture with the attachment form |
| F2 | C2: one assistant message is split over several JSONL lines (thinking, text, tool_use), so model time stops at the first thinking or text line | model time runs from a result/message to the next call or real reply; entries sharing a `message.id` are one message, a "reply" only when the whole message has no tool_use; fixture with split blocks |
| F3 | C3, Sp(c) step_of: `step_of` takes the last plain word of the whole command (`... | tail -3` gives `tail`) | step is the second positional after `done` within the `drive.py` segment; tests with a pipe, `&&` and `;` |
| F4 | C4: only the first script in a command is labelled, so a chained `drive.py done` loses its phase mark | a `done` mark is seen in any segment; decide and state how a multi-script call is labelled; test |
| F5 | C5, Sp(a) top five, Sp(c) lane sums: a foreground Agent call's interval and its subagent's intervals both count in the lanes; "Slowest" is crowded out by Agent, model and developer | foreground Agent calls linked to a subagent (`.meta.json`) are left out of lane totals and the top five; the top five lists script and tool labels only (decision logged); lanes sum to no more than the total in the fixture; the existing test expecting `Agent` first changes with a one-line reason in the report |
| F6 | C6, Sp(c) flag with value, R4: any lowercase positional becomes the subcommand (`parallel_tests.py tests`, `knowledge.py password`) | a subcommand is kept only if the script defines it (its `add_parser("<name>"` names, read from the script's own source, so nothing is hand-listed), and it is the first such word after the script; tests for `parallel_tests.py tests`, `knowledge.py password x`, `drive.py --run abc checks` |
| F7 | R1: text inside a heredoc counts as a script run (`drive.py merge` counted though none ran) | `scripts_in` ignores heredoc bodies; test with a heredoc whose body names a workflow script |
| F8 | R2: a background Agent ends at its first notification, which can be an interim one | a background call ends at its last notification for that task id; test with two notifications |
| F9 | R3: the swimlane axis keeps idle gaps over 30 minutes | gaps over the idle limit are compressed on the axis (marked as a break); test that a fixture with a 2-hour gap draws no tick beyond the busy span plus the break |
| F10 | C8: `record()` drops non-JSON lines, crashes on a non-object line; `flags()` raises `KeyError` on a script entry without `seconds`; rewrite not atomic | unreadable lines are kept as they were; non-object lines and malformed entries are skipped by `flags`; write to a temp file then `os.replace`; tests |
| F11 | C7: a background call launched before a resume and notified in the next session file is not matched | notifications are matched across all the run's main session files; test with two session files |
| F12 | C9 (existing in `scan`, newly relied on): `<local-command-stdout>`, slash-command echoes, interrupt markers and compaction summaries count as developer messages | `timing.py` leaves them out of the developer lane and phase cuts; `lookups.py`'s own output must not change (`test_lookups.py` unchanged and passing) |
| F13 | S, small cleanups | one helper for per-label calls and seconds (used by `analyse` and `slowest`); drop `legend`'s unused `with_background`; define `STEP` before `step_of` (or inline it); named unpacking in `parallel_tests.py` instead of `r[4]`; the 50% and five-run rule stated once in prose (docstrings refer to `FLAG_RATIO` and `HISTORY`) |

## Rejected (shown to the developer, not fixed)

- S Divergent Change (split rendering into its own module): `track_record.py` builds its page in one standard-library script; one file per script is the pattern.
- S bare event tuples, `spend` string keys, `line`/`lines` and single-letter names: judgement calls on the existing `scan` shape; renaming adds churn with no behaviour gain.
- S parallel_tests change "not asked for", Sp tests placed in `test_trial.py` and `test_drive.py`: both are in the ticket (the parallel_tests criterion; those are the existing retro and implement-spec text tests).
- Sp no file base-name label: the ticket allows one ("or a file's base name"), it doesn't require it.
- Sp model and developer bars in the swimlane: the ticket colours bars by lane, and those are lanes.
- Sp verify-jig row: the repo's feature map has to list a new script.
- Sp `skill_of` reads the run's `Skill:` line: that line is where the run's friction log names its skill; a missing file gives an empty skill, which is safe.
- Sp dark mode, table views, tiles: the `dataviz` skill the ticket says to load asks for them.
- Sp background scripts in script totals but not lanes: deliberate. Per-call seconds are what the slow flag measures; the ticket keeps background time out of the waiting agent's lanes.
- Sp dataviz loaded? Process question, not code; the grader reads the transcript.
