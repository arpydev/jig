# 26-27: review-change raw report

`claude/26-27` against `origin/main` (31d106b), commits 4ff7a3e, 306870f (#26), 667dc16 (#27). Saved word for word before triage or fixes.

## Standards

Standards review of 667dc16, 306870f and 4ff7a3e. I read the diff and the standards sources. I ran nothing.

**(a) Documented-standard breaches**

Hard:
- `skills/retro/scripts/lookups.py`, docstring. The diff adds "Prints the run's totals, how many times each workflow script ran, then one line per exploration" directly above the identical existing line. This is a stray duplicate, left by a bad merge or edit. It breaks the "Don't write docs that repeat the code" and "Remove stale or redundant comments" rules in `skills/codebase-design/SKILL.md`, "Code that explains itself". Delete one copy.

None found:
- New comments in `lookups.py` follow the `why:` rule. The `# why: the code index trial's dates; remove after the trial decision` line also carries a removal date, as `preferences.md` asks.
- `code_index.py` and `extract_typescript.mjs` carry no non-`why:` comments.
- The new GLOSSARY entry follows the existing `_Avoid_` format.
- README and `verify-jig` rows are present for the new script.
- British English holds in the prose I read.

**(b) Judgement calls (baseline smells and usefulness checks)**

- **Middle Man.** `lookups.py` has `def run_cost(paths, scripts=None): return explore(paths, scripts)["cost"]`. It only delegates, and `record` could call `explore(...)["cost"]` directly. Inline it.
- **Speculative Generality (mild).** `code_index.py` has `EXTRACTORS = {"typescript": (...)}`, and `refresh` loops over languages, yet only TypeScript exists. The reference doc justifies this ("A new language adds only an extractor"). Whether the spec needs it is a developer call. The entry-shape contract does carry real value.
- **Nobody asked for it, unrelated churn.** `tests/test_stage.py` splits `StageTest` into `StartTest`, `AdvanceTest`, `CheckTest` and `StayTest`. It has no link to #26 or #27. Confirm it belongs in this change, or drop it.
- **Nobody asked for it, possibly.** The `graph.mjs` prose line removal and the `JSDOC_TYPE` ratchet change come from 4ff7a3e. They look like a ratchet fix. Tooling enforces the ratchet, and the new test covers it, so I raise no issue.
- **Primitive Obsession (mild).** `lookups.py` reads and writes the trial table as markdown text with regexes: `table_rows` (it hard-codes `len(cells) == 7`), `last_check` and `checked`. A column change would break the `7` silently. Derive it from `COLUMNS` (`len(COLUMNS) + 2`).
- **Mysterious Name.** `answer` in `code_index.py` and `explore` in `lookups.py` (it returns lines, cost and script runs) are vague. `exploration_summary` and `entries_for` would say more. Minor.
- **Duplicated Code (mild).** `checked` and `record` both do the same sequence: `os.makedirs(run_data)`, open the file, write the text. A small `write_table(path, text)` would serve both. Also, `month_after` loops over 31/30/29/28 to clamp the day. `calendar.monthrange` is the standard way to get the last day of a month.
- **Tautological test risk.** I did not read `tests/test_code_index.py` or `tests/test_lookups.py` in full. Check that their expected values come from the fixtures and not from re-running the same logic.

Overall: one hard breach, the duplicated docstring line. The rest are optional tidy-ups.

ISSUES

## Spec

**(a) Missing or partial**
- Baseline rows. Spec 27: "Rows for the last five work-project `implement` runs before the code index are recorded from their transcripts and marked as the baseline → evidence: the table in the PR". The diff has the `--baseline` flag but no rows. This can only be met outside the diff, so check the PR body.
- Cold build time. Spec 26: "The cold build time on the work project is recorded in the PR". It is not in the diff, so check the PR body.
- Cold-build test. Spec 26 asks for a test that "stdout parses as JSON on a cold build". `test_a_cold_build_prints_progress_on_stderr_and_only_json_on_stdout` covers it.
- `writing-for-agents` review. Spec 26: "→ test: `writing-for-agents` review and the line count". `skills/ast/SKILL.md` is 40 lines. I did not check the core's skill line limit or whether the review was done.
- Retro test. Spec 27: "→ test: the retro step's text, in an existing retro test". I did not confirm that `skills/retro/SKILL.md` has a test asserting the new text. The diff to `tests/test_lookups.py` is mostly the status thresholds.

**(b) Scope creep**
- `skills/setup-workflow/scripts/ratchet.py` adds a `JSDOC_TYPE` skip, with a test in `tests/test_ratchet.py`. Neither issue mentions the comment ratchet. This is commit 4ff7a3e.
- `skills/diagram/scripts/graph.mjs` deletes a JSDoc line. It looks tied to the ratchet change and is not asked for.
- `tests/test_stage.py` splits `StageTest` into four classes. This is an unrelated refactor.
- `GLOSSARY.md` adds a "Code index" entry. Neither spec asks for it.
- `.claude/skills/verify-jig/SKILL.md` gets a row, which neither spec asks for.
- `lookups.py --checked <runData>` is a new option. Spec 27 says only "The retro step points at the table when a check is due". It does not say how the last check gets set.
- `lookups.py` changes `report()` and adds a "Run cost:" line to the normal output. The spec asked for totals, so this is probably fine.
- `code_index.py` reparses everything when a `tsconfig.json` changes, and drops deleted files. Both are reasonable, but neither is in the spec.

**(c) Implemented but looks wrong or fragile**
- Check-due count. Spec 27: "once 10 runs have used the index since the last check". `trial_status` counts rows with `r["date"] > checked`. A run recorded on the same day as the `--checked` date is never counted, and neither are runs from the days before it that were recorded afterwards. The row date is the last transcript timestamp, not the recording date.
- Month rule. Spec 27: "or a month has passed". After a check, "a month" is `month_after(checked)`. That is a reasonable reading, but untested at month ends.
- `lookups.py` docstring. The line "Prints the run's totals, how many times each workflow script ran, then one line per exploration" now appears twice. This is cosmetic.
- Stale index. Spec 26: "the first query after an edit reports a refresh". `refresh()` reports `refreshed` only for reparsed or removed files. A change to `tsconfig.json` with no source change also triggers a rebuild, but only through the reparsed set, so it is probably covered.
- Trial dates. Spec 27: "The trial dates are in one place, marked 'remove after the trial decision'". The marker is "why: the code index trial's dates; remove after the trial decision". The dates appear only in `lookups.py`, plus fixture dates in the tests. The test regex at `tests/test_lookups.py:226` seems to cover this.
- `callers`. Spec 26: "the callers query names the new symbol at the importer's line". `answer()` matches `e["symbol"] or e["name"]`, and re-export handling depends on the extractor. I did not run it. The tests exist (`test_renaming_an_export_reparses_importers_through_a_re_export`).

Nothing else in spec 26 or 27 looks missing. Commands and tests are present for all five queries, the shared store, one-file reparse, the nearest-tsconfig rule, package-name-only calls, the ast lookup exit codes and the shape documentation. The README Scripts index and the verify template are updated.

ISSUES

## Correctness

## Correctness review: arpydev/jig#26, #27 and commit 4ff7a3e

I ran the whole suite in a /tmp copy with `python3 -m unittest discover -s tests`: 370 tests pass, and `ratchet.py check` says ok. I tested the findings below in /tmp copies of the fixtures. Nothing was written in the repository.

### Bugs and gaps against the spec

1. **ours, medium.** `skills/ast/scripts/code_index.py` `refresh`/`importers`, lines about 93–122. A file that an existing import already points at can be created later, and the importer is not reparsed. The importer's import entry was stored with `from: null`, so `importers(index, changed)` never matches it. The importer keeps its unresolved entries until it is edited itself.
   - Reproduced: `cart.ts` imports `{ discount } from "./promo"` before `promo.ts` exists. I then created `promo.ts` and ran `callers discount`. It reports `reparsed: ["promo.ts"]`, and the cart.ts call still has `symbol: null, from: null`.
   - This breaks the promise in the issue and in `references/code-index.md` that "an answer is never stale".
   - Fix: also reparse files that have unresolved imports whenever new files appear, or match importers on the specifier.

2. **ours, medium.** Same function. Importers are reparsed only when the export tuple (name, symbol, from, package) changes. A change that only alters types (a return type, a property type, a method rename inside an exported class) leaves stale entries in files that resolve through it.
   - Reproduced: `a.ts` has `make(): Cart` and `b.ts` has `make().total()`. I changed `make` to return `Order`.
   - After the change, `callers Order.total` says `not found`, and `callers Cart.total` still lists `b.ts:2`.
   - The acceptance criterion only asks about exports, but the docs claim answers are never stale. Either note this limit in the reference, or widen the change test, for example by also comparing the exported declarations' type text.

3. **ours, low–medium.** `extract_typescript.mjs` `visit`/`importsOf`. CommonJS `require(...)` and dynamic `import()` are not recorded as imports.
   - `imports c.js` on a `require("./pricing")` file answers `not found: no imports in c.js`, which is a confident wrong answer for JavaScript (the issue says "TypeScript and JavaScript come first").
   - Such importers are also never found by the reparse step, so finding 1 applies to them too.

4. **ours, low.** `code_index.py` `answer`, line about 129: `(e["symbol"] or e["name"]) == subject`. When a call or type doesn't resolve, the query falls back to matching the name as written and reports `status: found` with `symbol: null`.
   - Reproduced: `callers discount` returned the unresolved `cart.ts` call as "found".
   - The reference says a name query "matches the declaration a site resolves to", so these text guesses are undocumented and can be false positives (any unresolved `x.total()` matches `total`). Either document them or leave them out.

5. **ours, low.** `code_index.py` `main`, line about 147. The file argument is resolved against the current directory (or `--repo`), but answers give paths from the checkout root.
   - Run from a subdirectory, copying a `file` from one answer into `imports <file>` gives `not found`.
   - An unknown or non-source file also answers `no imports in X`, the same as a real file with no imports. Neither case says the file isn't in the index. The ticket asks that "every answer says what it didn't find".

6. **ours, low.** `code_index.py` `store_path`/`save`. The store is shared by every worktree, and each query refreshes it against its own checkout. That makes concurrent use safe: `os.replace` is atomic, and the last writer wins with no corruption.
   - Two worktrees on branches whose files differ make each other reparse those files on every alternate query.
   - If any `tsconfig.json` differs between the branches, `rebuild = configs != index["configs"]` reparses the whole repository on every switch. On the work project that is a full cold build each time.
   - Also: a corrupt store file (for example after a full disk) gives a raw `json.load` traceback with no recovery. A missing `node` gives a `FileNotFoundError` traceback.

7. **ours, low.** `skills/retro/scripts/lookups.py` `trial_status`. Rows count towards the 10-run check only when `r["date"] > checked`, and a row's date is the transcript's last timestamp, not the day it was recorded.
   - A run recorded after a check on the same day is never counted. So is a run dated before the check but recorded after it.
   - Reproduced: 12 index runs dated on the day of the check give no "check due" message.
   - Fix: count the rows below the point where the check was made, or store the date each row was recorded.

8. **ours, low.** `lookups.py` `scan`. `datetime.fromisoformat` now runs on every entry. One timestamp without an offset mixed with `Z` ones raises `TypeError: can't compare offset-naive and offset-aware datetimes` (reproduced). This crashes the plain lookups report, which never read timestamps before.
   - Real Claude Code transcripts use `Z`, so the risk is small.
   - A parse guard (skip the entry with a warning) would keep the old report safe.

9. **ours, low.** `lookups.py` `record`. The run name is written into the table without escaping.
   - A name containing `|` makes `table_rows` skip the row, so running again adds a duplicate, which the acceptance criterion says must not happen.
   - Leading or trailing spaces have the same effect.
   - A hand-edited non-numeric queries cell crashes `int()`.

10. **ours, low (spec reading).** `lookups.py` uses `today >= TRIAL_ENDS`, so the "trial ended" message prints on 4 June 2027 itself. Issue #27 says "After 4 June 2027", and #26 says the trial "runs until 4 June 2027". `test_trial_ended` pins the `>=` reading. Confirm which reading was intended.

11. **ours, low (spec reading).** The `lookups.py` token total covers only the main transcripts. Subagent usage is left out, though it can be a large part of a run's cost. Issue #27 asks for "a run's tokens", so either include subagent tokens or say they're left out in the table header.

12. **ours, docs.** `.claude/skills/verify-jig/SKILL.md`, the new row's command `python3 -m unittest tests.test_ast tests.test_code_index` fails.
    - The error is `ModuleNotFoundError: No module named 'test_ast'`, because `tests/test_code_index.py` does `from test_ast import ...` and `tests/` has no `__init__.py`.
    - It works with `cd tests && python3 -m unittest test_code_index` or with `discover -s tests`. A run following the feature map gets a red result on correct code.

13. **ours, cosmetic.** In the `lookups.py` docstring, the line "Prints the run's totals, how many times each workflow script ran, then one line per exploration" is duplicated (an added line repeats the existing one).

### Weakened safeguards

14. **ours (4ff7a3e).** `skills/setup-workflow/scripts/ratchet.py`, `JSDOC_TYPE = re.compile(r"@(type|typedef|param|returns?|template|property|import)\b")`, used with `.match(body)`.
    - The whole line is skipped, including any prose after the tag. `* @param {Money} amount - in pence, before VAT, rounded down` is real explanation and now escapes the comment ratchet. So does `@returns` with a description.
    - The new test (`test_skips_jsdoc_type_lines_but_counts_their_prose`) has no tag line with prose, so the loosening isn't pinned.
    - Suggest exempting only tag lines with no prose after the type and name, and adding a test where `@param x - prose` still counts.

15. **ours (4ff7a3e).** `skills/diagram/scripts/graph.mjs` deletes the description "A graph as read from JSON, before checkGraph fills in labels and marks." This is explanatory text removed rather than kept, apparently to keep the ratchet count down. If the ratchet allows a description there, restore it with `why:`. If not, the deletion is a deliberate trade and should be noted in the commit.

16. `tests/test_stage.py` swaps section comments for separate classes. I checked it: no test was removed and no expectation changed.

### Tests

- Missing tests:
  - nothing covers a new file making an earlier unresolved import resolve (finding 1), or a type-only change (finding 2);
  - nothing covers a CommonJS file's imports (finding 3);
  - nothing covers a recorded row dated on or before the last check (finding 7);
  - nothing covers a JSDoc tag line with prose (finding 14).
- `ShapeTest` is sound: it checks all five kinds appear and every key's type, so it is not tautological. `test_renaming_an_export_reparses_importers_through_a_re_export` would go red if the reparse step broke.
- `test_totals_add_tokens_time_and_code_index_queries` reuses message id `m1` across two entries, so it does test that tokens are counted once per message. Good.

### Not checkable here

- The cold build time on the work project and the five baseline rows are PR evidence for #26 and #27, so this review can't confirm them.

ISSUES
