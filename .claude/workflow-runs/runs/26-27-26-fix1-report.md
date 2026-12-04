Both parts are done. The checks pass on the integration branch and on the ticket branch. Nothing was pushed, nothing was merged into main, and no issue was touched.

**Part 1: integration worktree, branch `claude/26-27`**
- **Commit:** `4ff7a3e` "Skip JSDoc type lines in the comment ratchet".
- **Counter:** `ratchet.py` now skips any comment line that starts with `@type`, `@typedef`, `@param`, `@returns`, `@return`, `@template`, `@property` or `@import`. The lines that only wrap a JSDoc block (`/**`, ` */` and a bare ` *`) were already skipped, because they are empty once the comment marks are removed.
- **One addition you didn't list: `@import`.** The diagram scripts have about 10 `/** @import {...} */` lines, and they carry types. Without it the check still fails, and you said not to raise baselines by hand. If you'd rather keep `@import` out, those lines need another fix.
- **`graph.mjs`:** after the change it still had one breach, a prose line inside a JSDoc block ("A graph as read from JSON, before checkGraph fills in…"). Your rule counts that as a comment, so I deleted it. The `RawGraph` name and `checkGraph`'s `@param {RawGraph}` / `@returns {Graph}` already say the same thing.
- **`tests/test_stage.py`:** I split `StageTest` into `StartTest`, `AdvanceTest`, `CheckTest` and `StayTest` and removed the four `# start`-style comments. The class names now carry the grouping. I added no `why:` comments, and the same 23 tests pass.
- **Baselines:** none raised. `ratchet.py check` printed `ok`, so nothing needed `lower`.
- **Full checks:** `python3 -m unittest discover -s tests && python3 skills/setup-workflow/scripts/ratchet.py check` ran 339 tests, OK, then `ok`.

**Test shown red:** `tests/test_ratchet.py::CommentsTest.test_skips_jsdoc_type_lines_but_counts_their_prose`. It writes an `.mjs` file holding one of each type tag, an inline `(/** @type {string} */ s)` and one prose line, and expects only the prose line (`a.mjs:4`) to be reported. Before the change it failed: lines 1, 2, 4, 6–10 and 12 were all reported.

**Break table:** each row is a change to `ratchet.py` and the tests that went red. The file was restored from a backup each time, and `cmp` confirmed it matches.

| Break | Tests that went red |
|---|---|
| Remove the JSDoc skip | test_skips_jsdoc_type_lines_but_counts_their_prose |
| Drop `@return` (keep `@returns`) | test_skips_jsdoc_type_lines_but_counts_their_prose |
| Drop `@import` | test_skips_jsdoc_type_lines_but_counts_their_prose |
| Drop `@type` | test_skips_jsdoc_type_lines_but_counts_their_prose |
| Drop `@template` | test_skips_jsdoc_type_lines_but_counts_their_prose |
| Skip every JSDoc line, prose too (regex matches anything) | test_skips_jsdoc_type_lines_but_counts_their_prose, test_counts_comment_lines_in_python_typescript_and_shell, test_limits_to_the_paths_given, test_a_new_comment_fails_the_starter_rule |

**Part 2: ticket worktree, branch `claude/26-27-26`**
- Merged `claude/26-27` cleanly (merge commit `af98a48`).
- The merge brought in no new breaches from #26's own files, so nothing else was committed. `ratchet.py check` printed `ok` there too.
- Tail of `drive.py checks 26-27 26`:
  ```
  Ran 359 tests in 167.797s

  OK

  checks passed in /Volumes/Development/personal/jig/.claude/worktrees/26-27-26; full output in /Volumes/Development/personal/jig/.claude/workflow-runs/runs/26-27-checks-26.log
  ```

**Not done:** nothing from the brief is left. The only departures are `@import` and the `graph.mjs` deletion above.

PASS
