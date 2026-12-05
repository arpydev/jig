## Run 32 review fixes: all 13 done

Fixes F1 to F13 are all fixed, test-first, in commit **a019c6f** on `claude/32` (`/Volumes/Development/personal/jig/.claude/worktrees/32-integration`). `drive.py checks 32` passes (424 tests). The comment ratchet passes, and `tests/test_lookups.py` is unchanged and passing. Nothing was pushed, merged or changed on the PR or issue.

**Seams under test** (the agreed seams from each F row's "What done looks like"):
- `timing.analyse(paths, scripts)`: F1, F2, F3, F4, F5, F8, F11, F12
- `lookups.scripts_in(command, scripts)` and `lookups.workflow_scripts(roots)`: F6, F7
- `timing.record(path, line)` and `timing.flags(line, lines)`: F10
- the `timing.py` command (page and printed summary): F5, F9
- `parallel_tests.py`'s summary line: F13

### Fixes (tests in `tests/test_timing.py`)
| # | What changed | Test (red first, then green) |
|---|---|---|
| F1 | `lookups.is_task_notification()` is the one shared predicate. `scan` reads `attachment`/`queued_command` notifications as a `notice` event | `test_a_notification_queued_as_an_attachment_ends_the_background_call` (red: wrong seconds) |
| F2 | `scan` gives each reply line its message id and records which messages called a tool. `timing.whole_messages` drops a tool message's text and thinking lines and ends a reply at its last line | `test_a_message_split_over_several_lines_is_model_time_up_to_its_call_or_its_last_line` (red: model 2 s, not 40 s) |
| F3 | `step_of` reads the second positional after `done` within the `drive.py` segment | `test_the_step_is_read_from_the_drive_py_segment_...` (red: `['tail','ok','status',...]`) |
| F4 | A `done` mark in any segment ends a phase. **Decision:** a call that runs several scripts is labelled by its first script | `test_a_done_after_another_script_in_one_call_still_ends_a_phase` (red) |
| F5 | Agent calls that started a subagent are left out of the lanes and the top five. The top five lists script and tool labels only. Lanes are now the union of their intervals per lane | `test_a_foreground_agent_call_is_left_out_of_the_lanes...` (red: tool 180 s, not 0); lanes add up to no more than the total |
| F6 | `workflow_scripts` returns each script's subcommands, read from its own source: literal `add_parser("x")` names plus names added in a `for name in (...)` loop. `scripts_in` keeps only the first word the script defines | `ScriptsInTest`, covering `parallel_tests.py tests`, `knowledge.py password hunter` and `drive.py --run abc checks` (red) |
| F7 | `lookups.without_heredocs` drops heredoc bodies before `scripts_in` and `step_of` read a command | `test_a_heredoc_body_that_names_a_script_is_not_a_run` (red: merge and done were counted) |
| F8 | A background call ends at its latest notification, whether that comes by tool-use id or task id | `test_a_background_call_ends_at_its_last_notification` (red: 50 s, not 170 s). This also covers the `agentId:` branch, which had no test before |
| F9 | The swimlane axis closes up gaps over the idle limit and draws a dashed marker titled `idle N min` | `test_the_swimlane_axis_closes_up_an_idle_gap_and_marks_it` (red: max tick 120, not 2) |
| F10 | `record` keeps lines it can't read as they were and writes through a temporary file then `os.replace`, removing the temporary file on failure. `flags` skips non-object lines and malformed entries | `HistoryTest`, 3 tests (red: crashes, and a truncated file / left-over `.tmp`) |
| F11 | Notifications are merged across every transcript in the run, keeping the latest for each id | `test_a_notification_in_the_next_session_file_ends_a_call_launched_before_the_resume` (red: 1 s, not 300 s) |
| F12 | Command output, slash-command echoes, interrupt markers and compaction summaries are left out of the developer lane and the phase cuts (in `timing.py` only) | `test_command_output_interrupts_and_summaries_are_not_developer_messages` (red: 30 s, not 120 s) |
| F13 | One `per_label` helper serves both `analyse` and `slowest`. Also: `legend`'s unused parameter dropped, `STEP` defined before `step_of`, a `Result` named tuple in `parallel_tests.py`, and the docstrings now refer to `FLAG_RATIO` and `HISTORY` (the 50% and five-run rule stays in prose once, in `retro/SKILL.md`; the printed line is built from the constants) | No behaviour change, so there's no new red. Existing tests stay green, and break B24 shows they guard it |

**Changed existing test (F5):** the top-five test expected `Agent` first. It now expects `drive.py checks, drive.py merge, Read, drive.py`, because the Agent call's 60 s is its subagent's own calls, which are already counted.

### Break table
Each break was applied by a script in `/tmp/jig32-breaks/`, then the file was restored from a backup copy (not git) and checked identical with `filecmp`.

| Break | Tests red |
|---|---|
| B1 F1: attachment form ignored | 2 |
| B2 F1: predicate never true | 5 |
| B3 F2: a tool message's lines count as replies | 1 |
| B4 F2: reply ends at its first line | 1 |
| B5 F3: step is the last plain word | 1 |
| B6 F3: whole command not split into segments | 2 |
| B7 F4: done mark only on a `drive.py done` label | 1 |
| B8 F5: subagent Agent calls kept | 2 |
| B9 F5: lanes summed, not unioned | 1 (after I added the assertion) |
| B10 F5: top five over every lane | 1 |
| B11 F6: any plain word is a subcommand | 4 |
| B12 F6: no subcommands read | 7 |
| B25 F6: loop names not read | 1 |
| B13 F7: heredoc bodies kept | 1 |
| B14 F7: heredoc never ends | 1 (after I added the assertion) |
| B15 F8: first notification wins | 2 |
| B16 F11: own file's notifications only | 1 |
| B17 F11: merge keeps the first | 1 (after I added the assertion) |
| B18 F12: non-developer lines kept | 1 |
| B19 F9: axis as one stretch | 1 |
| B20 F9: no break marker | 1 |
| B21 F10: unreadable lines dropped | 1 |
| B22 F10: write in place | 7 |
| B22b F10: temporary file left behind | 1 |
| B23 F10: zero-call entries read | 1 |
| B24 F13: slowest modules sorted by name | 1 |

On the first pass, B9, B14, B17 and B22 caught nothing. I added assertions for B9, B14 and B17. For B22 I rewrote the failure test to fail mid-write with a lone surrogate, which then needed the temporary-file cleanup (shown red first). All four now go red.

### Smoke test (real run 382199a9, scratch folder `/tmp/jig32-smoke`)
- **Minutes per lane:** 57.3 in total: model 22.1, script 9.8, tool 9.8, developer 16.4.
- **Top five labels:** Bash 577 s (73 calls), drive.py checks 302 s (3), ratchet.py check 208 s (6), parallel_tests.py 68 s (1), mcp:preview_start 3 s (1). No script was flagged as slower than usual.
- **Swimlane axis:** it compresses. The wall-clock span is 157 min; the axis ends at 50 min with one marker for a 99-minute idle gap.
- **Real-run faults F6 to F9:** none of the four show any more.
  - F6: labels are now `parallel_tests.py` and `ratchet.py check`, with no stray positional arguments.
  - F7: no `drive.py merge` is counted.
  - F8: the two background Agent calls run 1235 s and 241 s.
  - F9: the gap is compressed, as above.

### Open or worked around
1. **`drive.py red` ran in the wrong worktree.** It runs in the ticket worktree `32-32`, which is already merged. I passed `bash -c "cd <integration worktree> && python3 -m unittest ..."` to make it run here. Every red run printed "non-test code had already changed, so it doesn't count as test-first", because it checks `32-32` against its base. The failing runs did happen before each fix's code.
2. **`lookups.py` output changed on the real run, as F7 intends.** Script runs went from `ratchet.py x4` to `x3`; the dropped one was counted from a 29-line heredoc body. The exploration lines are identical.
3. **Lanes can still add up to more than the total when subagents run in parallel.** On the real run they sum to 58.1 min against a 57.3 min total, because background subagents work alongside the main session. The fixture requirement holds.
4. **One background call has no notification to end at.** A background `drive.py checks` inside a subagent shows 0 s. No notification for its task exists in any transcript (the subagent's only notification came before the launch and names a different task), so it falls back to the launch acknowledgement. This is a gap in the data, not in the code.
5. **Beyond F6's literal-name rule:** I also read names added in a `for name in (...)` loop (`drive.py next`/`status`, `ratchet.py check`/`lower`/`list`), tested and shown red first.

PASS
