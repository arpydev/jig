# 32: acceptance criteria to proof (after review fix a019c6f)

All tests below pass in the full suite (`runs/32-e2e.md`: 424 tests). Test names are in `tests/test_timing.py` unless another file is named.

| Criterion | Code | Proof |
|---|---|---|
| Each call timed tool_use to tool_result, one lane, gaps over 30 min left out | `timing.agent_calls`, `interval` | `test_each_call_is_timed_and_put_in_one_lane_leaving_out_long_gaps`, `test_a_message_split_over_several_lines_is_model_time_up_to_its_call_or_its_last_line`, `test_parallel_calls_in_one_message_count_the_model_time_once` |
| A subagent's calls counted under it through `.meta.json` | `timing.analyse`, `read_meta` | `test_a_subagents_calls_are_counted_under_it_through_its_meta_file`, `test_a_foreground_agent_call_is_left_out_of_the_lanes_as_its_subagent_counts_there` |
| Background call timed to its notification, marked background, not the waiting agent's time | `lookups.scan` (`is_task_notification`, attachment form), `timing.agent_calls` | `test_a_background_call_runs_to_its_notification_and_is_not_the_waiting_agents_time`, `test_a_notification_with_only_a_task_id_is_matched_through_the_launch_result`, `test_a_notification_queued_as_an_attachment_ends_the_background_call`, `test_a_background_call_ends_at_its_last_notification`, `test_a_notification_in_the_next_session_file_ends_a_call_launched_before_the_resume` |
| Script runs totalled by script and subcommand, flags before the subcommand | `lookups.scripts_in`, `workflow_scripts` | `test_script_runs_are_totalled_by_script_and_subcommand`, `test_each_script_knows_the_subcommands_its_source_defines`, `test_a_subcommand_is_only_a_word_the_script_defines`, `test_a_heredoc_body_that_names_a_script_is_not_a_run` |
| Phases end at `drive.py done <step>`; without them, split at developer messages | `timing.phases`, `step_of` | `test_phases_end_at_each_drive_done_step`, `test_the_step_is_read_from_the_drive_py_segment_of_a_piped_or_chained_command`, `test_a_done_after_another_script_in_one_call_still_ends_a_phase`, `test_a_run_without_the_driver_is_split_at_developer_messages`, `test_command_output_interrupts_and_summaries_are_not_developer_messages` |
| Page self-contained, no http URLs, swimlanes, phase and script charts, trend | `timing.render`, `swimlanes`, `bars`, `trend` | `test_the_page_is_self_contained_with_a_lane_per_agent_and_every_chart`, `test_the_swimlane_axis_closes_up_an_idle_gap_and_marks_it` |
| No label holds command text, a folder path or result content | `timing.label_of`, `lookups.scripts_in` | `test_no_label_shows_command_text_a_folder_or_a_result`, `test_a_subcommand_is_only_a_word_the_script_defines` |
| `timing.jsonl` one line per run, listed fields only, rerun replaces | `timing.line_for`, `record` | `test_each_run_has_one_line_with_the_listed_fields_and_a_rerun_replaces_it`, `test_a_rerun_keeps_lines_it_cannot_read_as_they_were`, `test_a_write_that_fails_leaves_the_old_file_whole` |
| Top five printed; flag at 50% or more above the median of the last five runs | `timing.slowest`, `flags`, `summary` | `test_the_summary_prints_the_top_five_and_flags_scripts_half_again_above_their_median`, `test_the_flag_skips_lines_and_entries_it_cannot_read` |
| `lookups.py` output unchanged after sharing `scan()` and `scripts_in()` | `lookups.explore` | `tests/test_lookups.py` unchanged and passing. Exception, deliberate (F7): a heredoc body naming a script no longer counts as a script run |
| `parallel_tests.py` summary names the five slowest modules with seconds | `parallel_tests.main` | `tests/test_parallel_tests.py::test_the_summary_names_the_five_slowest_modules_with_their_seconds`; seen in the e2e output |
| Retro run-cost step runs `timing.py`; implement-spec step 8 leaves out `-timing.html` | `skills/retro/SKILL.md`, `skills/implement-spec/SKILL.md` | `tests/test_trial.py::test_retro_run_cost_step_runs_timing_on_the_same_sessions`, `tests/test_drive.py::test_step_8_keeps_the_timing_page_out_of_the_repository` |
| `timing.py` row in the README Scripts index | `README.md:55` | the row is there |

## Draft ticket wording made stale by the fixes (draft only, not posted)

- Replace "It prints the top five slow spots by total time." with: "It prints the top five slow spots by total time among script and tool labels. Model and developer time, and an Agent call whose subagent is already counted, are left out."
- Replace "`scripts_in()` also returns the subcommand (the first word after the script that isn't a flag)" with: "`scripts_in()` also returns the subcommand: the first word after the script that the script itself defines as a subcommand (its `add_parser` names), so a positional argument never becomes a label."
- Replace "`lookups.py`'s output doesn't change." with: "`lookups.py`'s output doesn't change, except that text inside a heredoc no longer counts as a script run."
