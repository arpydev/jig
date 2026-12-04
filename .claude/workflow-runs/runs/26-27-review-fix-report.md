## Run 26-27 review fixes: all 11 items done, suite and checks green

I checked the branch first: it printed `claude/26-27`. Everything is in one commit, **8440c82** "Fix the 26-27 review findings", in /Volumes/Development/personal/jig/.claude/worktrees/26-27-integration. Nothing was pushed or merged, and no issue was touched.

Every behaviour fix had its test written first and seen failing:
- items 1 and 7: three failures plus one assertion error;
- item 6: failed on an empty list;
- items 3, 4 and 9: four failures and one TypeError;
- item 5: the new ratchet test failed.

The month-end test and the `COLUMNS` count were refactors of behaviour that already worked. Their tests passed on the old code, so the break table below is their proof.

### Per item
1. **C1** `code_index.py` `refresh`: when files are added, it also reparses files with an import that has `from` null and `package` null (new `unresolved()`). Test: `StoreTest.test_a_new_file_resolves_an_import_written_before_it_existed`. `cart.ts` imports `./promo` before the file exists; once `promo.ts` is created, the call resolves to `promo.ts`, and the reparse list is exactly `["cart.ts", "promo.ts"]`.
2. **C2** (docs only, the entry shape is unchanged):
   - `references/code-index.md` now says a change that only alters types does not reparse the files importing it; edit the importer or delete the store to rebuild it.
   - `SKILL.md` now says "the answer follows every edited file" instead of "never stale", with a pointer to that limit. It is still 40 lines; `test_ast`'s line-limit test passes.
3. **C11** `lookups.py`: the token total now reads `<session-id>/subagents/*.jsonl` next to each main transcript, counted once per message id. Test: `test_tokens_include_the_runs_subagents_once_per_message`. Its fixture has two subagent files, a message id repeated in one of them, and a sibling session that must not be counted. The rerun baseline is below.
4. **C7**:
   - `--checked` now writes `Last check: <date> after <N> rows`, and `trial_status` counts only the rows after N.
   - An old `Last check: <date>` line is still read the old way, by date.
   - Tests: `test_a_check_counts_the_rows_recorded_after_it_whatever_their_dates` (rows dated before the check still count) and `test_checked_records_the_row_count_and_later_rows_count`.
   - The old date format is still covered by the existing `test_check_due_after_ten_index_runs_since_the_last_check`.
5. **C14** `ratchet.py`: a JSDoc tag line is skipped only when nothing follows the tag except a type, and a name where the tag takes one (`@import` lines are still always skipped). Test: `test_counts_a_jsdoc_tag_line_that_carries_prose`. Both `@param {T} x - prose` and `@returns {T} prose` count.
   - **One change beyond the brief:** the comment extractor now cuts a comment's text at its closing `*/` (`note.split("*/")[0]`) instead of deleting the `*/`. Without that, the new rule saw the code after inline casts like `(/** @type {string} */ s) =>` and raised 59 false breaches in `skills/diagram`.
   - With the change, `ratchet.py check` prints `ok`, so it surfaced no real breaches.
6. **C3** `extract_typescript.mjs`: `require("x")` and `import("x")` with a string-literal argument are recorded as `*` imports, resolved to a file or a package. Test: `QueryTest.test_imports_includes_require_and_dynamic_import_in_a_javascript_file`, on a `.js` fixture; `import(name)` with a variable is ignored.
7. **C5/C6** `code_index.py`:
   - A file not in the index answers `"<file> is not in the index"`, while a file with no imports still answers "no imports in …". Test: `AnswerTest.test_a_file_outside_the_index_is_reported_as_not_in_the_index`.
   - A corrupt store is rebuilt from scratch, with `code index: the store was unreadable, rebuilding it` on stderr. Test: `test_a_corrupt_store_is_rebuilt_from_scratch_with_a_note`.
   - Without `node`, it exits 1 with the single line `code_index.py: node is not installed or not on PATH` and no traceback. Test: `test_a_missing_node_exits_non_zero_with_one_line`, which runs with a PATH that holds only git.
8. **C4**: `references/code-index.md` now says a site that doesn't resolve is matched by its name as written and carries `symbol: null`. I also documented the new "not in the index" answer and that `require`/`import()` give `*` imports.
9. **C8/C9**:
   - A timestamp with no offset is read as UTC. Test: `test_a_timestamp_with_no_offset_is_read_as_utc`, which mixes `Z`, no offset and `+00:00` and gets 25 minutes.
   - Run names are stripped, and a name containing `|` exits with a message. Test: `test_run_names_are_stripped_and_a_pipe_is_refused`.
10. **C12** `.claude/skills/verify-jig/SKILL.md`: the command is now `(cd tests && python3 -m unittest test_ast test_code_index)`. Run from the worktree, it gave `Ran 41 tests … OK`.
11. **Standards** in `lookups.py`:
    - deleted the duplicated docstring line;
    - the row check is now `len(COLUMNS) + 2`;
    - inlined `run_cost` into `record` (its only caller), and the tests now call `explore(...)["cost"]`;
    - `month_after` now uses `calendar.monthrange`. Test: `test_month_rule_clamps_to_the_end_of_a_shorter_month` (31 Jan 2027 → 28 Feb, 31 Jan 2028 → 29 Feb, 31 Dec → 31 Jan).
    - To share the counting with the subagent files, the token counting moved into a new `add_usage()`.

### Break table
Each break was scripted, the tests run, then the file restored from a backup copy and confirmed identical. No `.bak` files are left in the worktree.

| Break | Tests that went red |
|---|---|
| C1: no reparse of files with unresolved imports | test_a_new_file_resolves_an_import_written_before_it_existed |
| C1: unresolved check ignores `package` | test_a_new_file_resolves_an_import_written_before_it_existed |
| C5: "not in the index" message dropped | test_a_file_outside_the_index_is_reported_as_not_in_the_index |
| C6: corrupt store not caught | test_a_corrupt_store_is_rebuilt_from_scratch_with_a_note |
| C6: missing node not caught | test_a_missing_node_exits_non_zero_with_one_line |
| C3: `require` not recorded | test_imports_includes_require_and_dynamic_import_in_a_javascript_file |
| C3: `import()` not recorded | test_imports_includes_require_and_dynamic_import_in_a_javascript_file |
| C11: subagents not read | test_tokens_include_the_runs_subagents_once_per_message |
| C11: usage counted per entry, not per id | test_tokens_include_…, test_totals_add_tokens_time_and_code_index_queries, test_record_twice_keeps_one_row |
| C8: naive timestamp left naive | test_a_timestamp_with_no_offset_is_read_as_utc |
| C9: name not stripped | test_run_names_are_stripped_and_a_pipe_is_refused |
| C9: `\|` allowed | test_run_names_are_stripped_and_a_pipe_is_refused |
| C7: row count ignored | test_a_check_counts_the_rows_recorded_after_it_whatever_their_dates, test_checked_records_the_row_count_and_later_rows_count |
| C7: `--checked` writes no row count | test_checked_records_the_row_count_and_later_rows_count |
| C7: old date-only line not read | test_check_due_after_ten_index_runs_since_the_last_check |
| month end not clamped | test_month_rule_clamps_to_the_end_of_a_shorter_month |
| month end uses the wrong month's length | test_month_rule_clamps_to_the_end_of_a_shorter_month |
| row cell count off by one | test_record_twice_keeps_one_row, test_run_names_…, test_check_due_after_ten_…, test_a_check_counts_…, test_checked_records_… |
| C14: prose after a tag skipped | test_counts_a_jsdoc_tag_line_that_carries_prose |
| C14: code after an inline cast counted | test_skips_jsdoc_type_lines_but_counts_their_prose |

Every new test went red at least once, and every break turned at least one test red.

### New baseline (scratch runData only)
Recorded into `$TMPDIR/rf2627/runData/code-index.md`, not Connect's runData or the repository. I used the same sessions as before:
- CNT-4287 and CNT-4184: the sessions listed in their run records.
- CNT-4191, CNT-4187 and CNT-4186: I picked the sessions by rerunning the old `lookups.py` on the candidates. Each chosen session reproduced the old row exactly on date, calls, characters and tokens.

I compared only counts and numbers and copied no transcript content, so no personal or health data came into view.

| Run | Date | Code index queries | Exploration calls | Characters returned | Tokens | Minutes |
|---|---|---|---|---|---|---|
| CNT-4191 (baseline) | 2026-11-17 | 0 | 42 | 69782 | 26027379 | 73 |
| CNT-4187 (baseline) | 2026-11-18 | 0 | 31 | 139758 | 23777393 | 40 |
| CNT-4186 (baseline) | 2026-11-20 | 0 | 53 | 181247 | 50269846 | 104 |
| CNT-4184 (baseline) | 2026-11-27 | 0 | 53 | 179592 | 56990980 | 132 |
| CNT-4287 (baseline) | 2026-12-02 | 0 | 148 | 263054 | 56992922 | 318 |

Only the token totals changed from the old table (25.08M, 22.48M, 49.73M, 53.54M, 54.46M respectively).

### Final runs
- `python3 -m unittest discover -s tests`: `Ran 382 tests in 170.745s` / `OK`. `ratchet.py check` printed `ok`.
- `drive.py checks 26-27`: `Ran 382 tests in 171.820s` / `OK` / `checks passed in …/26-27-integration; full output in /Volumes/Development/personal/jig/.claude/workflow-runs/runs/26-27-checks-integration.log`. The log also holds ResourceWarning noise from `test_setup_workflow.py:430`, which this commit didn't touch.

### Worth knowing
- **Ratchet extractor change:** covered under item 5; it is the only change outside the approved list.
- **Extra reparses:** whenever any source file is added, files whose relative imports still don't resolve are reparsed too. That costs a little more on a repository with permanently broken imports.
- **Scratch files left in `$TMPDIR/rf2627/`:** the old `lookups.py` copy, the break scripts and the scratch runData. I didn't delete them.

PASS
