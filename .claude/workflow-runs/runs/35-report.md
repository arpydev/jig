**Seams** (the ticket's acceptance criteria, all tested at timing.py's public interface: `analyse()`, `token_flags()`, and the `python3 -I timing.py <runData> <run> <sessions…>` command with its page, `timing.jsonl` line and summary; the retro step is tested through SKILL.md text):
1. Tokens per agent and kind, a repeated message counted once.
2. First-call context, peak context and call count per orchestrating session.
3. Fork flag with the carried context.
4. Token totals in the `timing.jsonl` line, one line after a rerun.
5. Median flag covers token totals.
6. Token chart on the page, still self-contained.
7. Summary names the biggest token spenders.
8. Retro run-cost step makes the biggest spender a candidate.

**Shapes counted first** in a real transcript (251 assistant usage lines):
- Usage keys are `input_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens` and `output_tokens`.
- A message id repeats on 1 to 4 lines: 59 ids on 1 line, 55 on 2, 18 on 3, 7 on 4.
- Forks have no marker field. A fork's leading assistant message ids repeat an earlier session's: 87 of 193 ids in the pair I checked.
- So a fork is a session whose leading messages were already counted in an earlier listed file, and what it carries over is the context of the last of them.

**Design choices**
- A message counts once, in the first listed file.
- Uncached `input_tokens` counts with cache writes. The ticket names only three kinds.
- Context is uncached input plus cache writes plus cache reads.
- A session's calls, first call and peak cover only its own messages, not the carried ones.
- `lookups.py` and `scan()` are untouched, so the code index trial's total is unchanged.

**Acceptance criteria, with tests in `tests/test_timing.py` unless noted**
Command: `python3 -m unittest tests.test_timing tests.test_trial`, which ran 52 tests, OK, before the last test additions. After them the file ran 38 tests, OK. The `drive.py checks` run covered all 437 tests.
1. `TokensTest.test_tokens_are_totalled_per_agent_and_kind_and_a_repeated_message_counts_once`. The fixture is main `s1`, a fork `s2` repeating `m1` and `m2`, and one subagent. Expected: s1 (70000, 53005, 600), s2 (60000, 501, 40), subagent (9000, 9103, 100).
2. `TokensTest.test_each_orchestrating_session_has_its_first_call_context_its_peak_and_its_calls`. s1 gives (50003, 52001, 3) and s2 gives (60501, 60501, 1). The peak is a middle call, so "last call" would fail.
3. `TokensTest.test_a_session_that_began_as_a_fork_has_the_context_it_carried_over` (carried 52001). Also `test_a_shared_message_after_the_sessions_own_is_counted_once_and_is_no_fork`.
4. `CommandTest.test_each_run_has_one_line_with_the_listed_fields_and_a_rerun_replaces_it`, extended. It runs twice and checks one line, with `tokens` = cache_read 4500, cache_write 4200, output 80, orchestrators 4260, subagents 4520.
5. `CommandTest.test_a_token_total_half_again_above_its_median_is_flagged`. It checks exactly 50% above (flagged), 49% (not flagged), no history (not flagged), junk lines, and the run's own old line. It also checks the printed "More tokens than usual" section.
   - `CommandTest.test_the_token_median_is_over_the_last_five_runs_only` covers the history window.
6. `CommandTest.test_the_page_is_self_contained_with_a_lane_per_agent_and_every_chart`, extended. It checks the Tokens heading, 2 `token-bar` groups, segment titles per kind and that segments are stacked end to end. Its existing no-`http`/`src=`/`href=` assertions still pass.
7. `CommandTest.test_the_token_summary_names_the_biggest_spenders_the_sessions_and_the_forks`. It expects `1. s1: 123,605 tokens (61%)`, `2. s2: 60,541 tokens (30%)`, `3. agent-abc12345: 18,203 tokens (9%)`. It also expects session lines such as `s1: first call 50,003, peak 52,001, 3 calls` and `s2: … began as a fork carrying 52,001`.
8. `tests/test_trial.py::test_retro_run_cost_step_makes_the_biggest_token_spender_a_candidate`. The step text in `skills/retro/SKILL.md` now says the biggest token spender and each "More tokens than usual" total are retro candidates.

**Run on a real input** (the largest transcript in this project, with 139 model calls). The output is aggregate numbers only; I wrote the run data to a temp folder and deleted it afterwards.
- Biggest spender: cf7cd5c2, 18,904,821 tokens (100%).
- Session line: first call 65,502, peak 233,984, 139 calls.
- Line tokens: cache_read 18662952, cache_write 201039, output 40830.
- That is about 99% cache reads, matching the ticket's shape for run 32.

**Break table** (17 breaks on `timing.py` and `SKILL.md`, restored from backup and compared each time; command `python3 /tmp/breaks35.py`):

| Break | Tests red |
|---|---|
| shared message counted again | totals, first/peak/calls, fork, flag, summary |
| fork carries the first shared context | fork, summary |
| carried also set mid-file | shared-after-own test |
| peak = last call | first/peak/calls, summary |
| first = last call | first/peak/calls, summary |
| context leaves out cache reads | fork, first/peak/calls, summary |
| uncached input dropped | totals, summary |
| repeated lines of a message added | totals, first/peak/calls, flag, summary |
| line lacks tokens | line test, flag |
| orchestrators also count subagents | line test |
| flag needs strictly above | flag test |
| flag ignores the run's own old line | flag test |
| median over all history, not the last five | last-five test |
| spenders smallest first | summary |
| chart bars not stacked | page test |
| chart drops a kind | page test |
| SKILL.md drops "so is the biggest token spender" | SKILL.md test |

The first run of the table showed three breaks with no red: carried-mid-file, all history, and chart stacking, plus two weak ones (chart drops a kind, SKILL.md wording). I added tests for each and reran. The table above is the rerun. No break is left uncaught.

**Open or worked around**
- **Red before code:** the first red (criterion 1) was recorded before any code. I then wrote the code for criteria 2 and 3 in the same slice, so those two tests never ran red. They are proven only by the break table. Reds for criteria 4 to 8 were recorded before their code, but `drive.py red` printed "non-test code had already changed, so it doesn't count as test-first" for them, since the code from slice 1 was already in the tree.
- **Existing test edits:** I added `usage` to some `fixture_run` entries. The timing numbers are unchanged. I also added `"tokens"` to the existing field-list assertion.
- **`merge claude/35`:** "Already up to date".
- **Checks:** `drive.py checks 35 35` passed (437 tests, ratchet ok). Committed on `claude/35-35`; I did not push or merge.

PASS
