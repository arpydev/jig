# Run 35 review (raw, before triage)

Fixed point: `main` (1f22667). Change: fd35369 on `claude/35`. Spec: arpydev/jig#35. Reviewers: Standards (sonnet), Spec (sonnet), Correctness (opus), fresh worker agents.

## Standards

**Standards review: #35 token usage in retro timing (fd35369)**

**(a) Documented-standard breaches**

No hard violations. One borderline case:

- **skills/retro/scripts/timing.py, `analyse()`.** `codebase-design` says "One place for each fact". Each agent's tokens are held twice: `a["tokens"]` and a copy in `found["tokens"]["agents"]` (`dict(a["tokens"], name=a["name"], main=a["main"])`). The copy re-adds `name` and `main`, which already sit on the agent. `token_totals`, `biggest_spenders`, `token_chart` and `summary` could read `found["agents"]` directly. This is a judgement call.

**(b) Baseline smells and usefulness checks (all judgement calls)**

- **Stale docstring, and an unused variable.**
  - `tokens_of` says it returns `[(name, main, row)]`. It returns a list of row dicts.
  - The loop's `main` is unused, and `analyse` zips the result with agents instead.
  - Per "Code that explains itself", fix the docstring or drop `main`.
- **Mysterious Name: `cache_write`.**
  - It holds `cache_creation + input_tokens` (uncached input). The key says one thing and the number is another.
  - The docstring explains it, so a rename such as `fresh_input` would let the code carry the meaning.
  - `KIND_NAMES` shows "cache write" on the page, so the uncached tokens are also mislabelled for the reader.
- **Duplicated Code: `token_flags` and `flags`.** Both take a median over the last `HISTORY` other runs, compare against `FLAG_RATIO`, and skip malformed lines. A shared "past values for a key" helper would remove the repeated validation.
- **Assigned lambda in a loop.** `number_of = lambda key: ...` inside `read_usage`. A small named function is clearer. Its name is also too close to the `number` helper in `token_flags`.
- **Primitive Obsession (mild).** The usage row is a bare dict with the keys `cache_read`, `cache_write`, `output`, `context`, `calls`, `first`, `peak` and `carried`. The same keys travel through five functions, and a typo would only show up at run time. A small dataclass would be the fix, but it may be more than the repo's style wants.
- **Magic numbers in `token_chart`.** `left, row = 150, 28` and `WIDTH - left - 110` have no names. Check `swimlanes` for the same constants and share them if they match.
- **Feature Envy (mild).** `summary` builds the orchestrating-session lines inline. Pulling them into a `session_lines(found)` function, as `slowest` and `biggest_spenders` are, would keep `summary` flat.
- **skills/retro/SKILL.md, against `writing-for-agents` (sprawl, and restating the environment).**
  - The retro step is now one very long sentence. It lists the chart's split, the totals, "first-call and peak context" and the fork note.
  - The script already prints and renders all of that, so the prose is a cache of the script's output.
  - It would be shorter as "see where its tokens went" plus the candidate rule, which is the only part the agent needs.
- **Brittle test.**
  - `test_retro_run_cost_step_makes_the_biggest_token_spender_a_candidate` in tests/test_trial.py asserts exact phrases from the prose. It would fail on any rewording and says nothing about behaviour.
  - A neighbouring test already does the same, so it follows the repo's pattern. It does pin the prose to the script's heading, "More tokens than usual", which is a real contract.
  - The other new tests use hand-computed expected numbers, so they are not tautological.
- **Test readability.** In `test_a_token_total_half_again_above_its_median_is_flagged`, the `past` fixture mixes valid lines, a bare `5`, a string `"x"`, a `True` and the run's own line. The final assertion only checks `in` and `not in` on a string. It would be clearer as two tests, one for malformed input and one for the threshold.

PASS

## Spec

Spec review of #35 (diff main...HEAD, commit fd35369). One partial requirement, one possible wrong implementation, and some small additions. I did not run the tests.

(a) Missing or partial
- Likely to touch: "`lookups.py` (`scan()`'s usage)" and "`tests/test_trial.py`". `lookups.py` is untouched. The `test_trial.py` change is a 7-line test addition, not a `scan()` change. This is only a "likely to touch" note, not an acceptance criterion, so the omission looks fine. It does leave two separate token counts. `lookups.py --record` still adds all token kinds together, and `timing.py` now has its own per-kind count.
- Every acceptance criterion has a matching test and an implementation. I found no missing criteria.

(b) Not asked for
- The chart's `<p>` says "a message repeated in a forked session counts once". This is harmless.
- The summary prints an "Orchestrating sessions" block. The spec asks for the figures per orchestrating session, and puts them under the printed summary only for the biggest spenders. The block is reasonable and the `SKILL.md` text mentions it.
- The `SKILL.md` run-cost step also makes "each total under 'More tokens than usual'" a candidate. The spec said "(and any flagged token total)", so this is asked for.
- The `timing.jsonl` line gains "orchestrators" and "subagents" totals. The spec asks for these.

(c) Implemented but possibly wrong
- Spec: "split into cache reads, cache writes and output". `read_usage` adds uncached `input_tokens` into `cache_write` (`"cache_write": write + uncached`). The docstring explains it, but the spec names no uncached kind. This inflates "cache write" and the line's `cache_write` total, which is then compared against past medians. Uncached input is usually tiny, so the effect is small. It is a silent design choice.
- Spec: "A message that appears in several session files … counts once, by its message id." A message with no id gets the key `("line", number)`. That key is per file, so two files can collide on line numbers. Two different id-less messages at the same line number in different files would count as one, which is wrong, and the same message at different line numbers would count twice. It should be rare, because real usage entries have ids.
- Spec: "A session that started as a fork, with the context it carried over." `carried` is the context of the last leading already-seen message. A message counts as already seen only if an earlier listed transcript read it. A fork listed before its parent shows no fork and counts the shared messages itself. This depends on the order of the listed sessions, and the code does not state that assumption beyond "in the first listed".
- Spec: "context at the first call … its peak context … number of model calls". `calls` counts distinct new messages only, so a fork's carried-over messages are not counted as calls. That matches "counts once", and I think it is right.

PASS (the spec is met, with the minor caveats above)

## Correctness

Correctness review, #35 (fd35369). Existing tests: 52 pass (`python3 -m unittest tests.test_timing tests.test_trial`). I checked each edge case below with a scratch script in /tmp/rv35; no repo files were touched.

**Findings**

1. **ours: `skills/retro/scripts/timing.py` `token_flags` (~line 409) flags zero against a zero median.** The check is `value >= FLAG_RATIO * median(past)`, and 0 >= 0 is true. So a run with no subagents, after past runs with no subagents, prints "subagents: 0 against 0" under "More tokens than usual". SKILL.md makes every flagged total a retro candidate, so this creates a false candidate.
   - Confirmed: `token_flags({"run":"9","tokens":{"subagents":0}}, [{"run":"1","tokens":{"subagents":0}}])` returns `[('subagents', 0, 0)]`.
   - Fix: require `median(past) > 0` (or `value > 0`).
   - The same `>=` with a zero median exists in `flags()` for seconds per call (**existing**), but a zero there is unlikely.

2. **ours: `read_usage` (~line 208) gives a message with no id the key `("line", number)`.** The same line number in two different transcripts gives the same key, so `tokens_of` treats the second as already counted. Its tokens are dropped, and it can be marked as a fork carrying context.
   - Confirmed: two sessions each with one id-less assistant line at line 0 give `[(100, 1, None), (0, 0, 999)]`. The second session shows 0 tokens, 0 calls and carried=999.
   - Fix: include the path in the fallback key, e.g. `(path, number)`. `lookups.add_usage` uses `len(usage_by_message)`, which has the same kind of clash, but it only feeds a sum (existing, and harmless there).
   - No test covers id-less lines.

3. **ours: `tokens_of` (~line 213) depends on the order the sessions are passed in.** The first session listed owns the shared messages. If the developer passes the fork before its parent (the retro passes "the same sessions as lookups.py", in no set order), the fork gets the parent's whole history and the parent shows 0 tokens, 0 calls and "began as a fork".
   - Confirmed: order p,f gives `[(300,None),(300,200)]`; order f,p gives `[(600,None),(0,200)]`.
   - This breaks the ticket's "counts once, by its message id" in the fork's favour, and the fork-carried figure goes on the wrong session.
   - Fix: sort the main transcripts by first timestamp before `tokens_of`, or say in SKILL.md that parents must come first.
   - The same thing happens if one session path is passed twice: the copy shows 0 calls and is reported as a fork.

4. **ours: `read_usage` `number_of` accepts `bool`** (`isinstance(True, int)`). `token_flags.number` rejects bools, so this is inconsistent. Low impact.

5. **ours, cosmetic: in `token_chart` (~line 598) a segment is drawn at least 1 px wide (`max(1.0, width)`), but `x` only moves on by the real `width`.** A tiny segment, e.g. output against 100k cache reads, overlaps the next segment slightly. The stacking test only uses `places=0` on a fixture where this doesn't happen.

6. **existing: `read_usage` calls `entry.get("type")` unguarded,** so a JSON line that isn't an object (e.g. `5` or `[1]`) would raise AttributeError. In practice `lookups.scan` (lookups.py ~line 316) reads the same file first with the same unguarded `entry.get` and would crash first, so the diff adds no new failure.

**Weakened safeguards**

- None. The only test expectations that changed are additions: the line's field list gains `tokens`, the headings gain `Tokens`, and the `fixture_run` replies gain usage without changing their timings. No guards or validation were removed.
- `record()` is unchanged, and the "rerun replaces the line" test still runs twice and checks there is one line, now with `tokens`.

**Tests**

- **Always passes:** `test_the_token_summary_names_the_biggest_spenders_the_sessions_and_the_forks` has `assertNotIn("began as a fork carrying 5000", sessions.split("s2:")[0])`. The output is comma-formatted, so the string "5000" can never appear and the check passes even if s1 were wrongly marked as a fork. Use `assertNotIn("began as a fork", ...)` on the s1 row.
- **Not covered by any test:**
  - a zero median (finding 1)
  - id-less assistant lines in two files (finding 2)
  - sessions passed with the fork before its parent (finding 3)
  - an agent with zero tokens in the chart or summary: it still shows as "0 tokens (0%)" in the spenders list, which is untested and unneeded
- **Acceptance criteria:** all eight have a test. "Page stays self-contained" relies on the existing `assertNotIn("http", page.lower())`, which also covers the token chart.
- **Unneeded code or tests:** none found. Every new piece maps to the ticket. The ticket listed `lookups.py` `scan()`'s usage as likely to change; it was left alone and the usage is re-read separately. That is fine, but `lookups --record` still counts tokens without the fork deduplication.

ISSUES

Summary: Standards 0 hard, ~10 judgement calls (worst: stale `tokens_of` docstring / duplicated token copy). Spec PASS, 3 caveats (worst: order-dependent fork attribution). Correctness 5 ours + 1 existing, 1 always-passing assertion (worst: fork-before-parent order misattributes tokens).
