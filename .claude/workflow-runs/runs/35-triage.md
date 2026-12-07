# Run 35 review triage

Raw reports: 35-review.md. Fixes: 0522a5a, 5b0141f (review-fix implementer, report 35-review-fix-report.md).

## Confirmed and fixed
- C1 zero total flagged against zero median → flag only when median > 0.
- C2 id-less message key collides across files → key includes the path.
- C3 / Spec order-dependence → order sessions by when their own session began (first entry with sessionId == file name), then path; repeated paths dropped. Second pass added after real data showed forks share their parent's first timestamp.
- C4 bools counted as tokens → shared `is_count`.
- C5 tiny chart segment overlapped the next → advance by drawn width.
- Always-passing assertion (s1 "no fork") → asserts no "began as a fork" in s1's row.
- Standards: stale `tokens_of` docstring and unused `main`; token rows held twice (`found["tokens"]`) against codebase-design "one place for each fact"; retro SKILL.md timing step sprawl (writing-for-agents).

## Rejected (developer may overrule)
- `cache_write` includes uncached input (Standards name, Spec caveat): the ticket names three kinds; uncached input is fresh like a cache write and tiny; docstring says why.
- Merge `flags` and `token_flags`: different key shapes, two short loops; a shared helper adds a seam for two callers.
- Dataclass for usage rows; named chart constants; `session_lines` extraction: the module uses plain dicts and inline layout numbers throughout.
- Step-text test is brittle: the ticket's AC asks for exactly this test, matching its neighbour.
- Split the malformed-lines flag test: readability only.
- Spec: `lookups.py scan()` untouched: "likely to touch", not an AC; timing.py re-reads usage itself.

## Existing, reported not fixed
- `read_usage` and `lookups.scan` call `entry.get` on a JSON line that may not be an object (AttributeError); `lookups.scan` hits it first.
- `lookups.add_usage` falls back to `len(usage_by_message)` for id-less messages; only feeds a sum.
- `flags()` also flags at a zero median for seconds per call.
- `lookups.py --record` still counts tokens without fork de-duplication.

## AC to proof
| AC | Code | Proof (tests/test_timing.py unless noted) |
|---|---|---|
| Tokens per agent and kind; repeated message counts once | `read_usage`, `tokens_of` | test_tokens_are_totalled_per_agent_and_kind_and_a_repeated_message_counts_once; …order…; …session_given_twice…; …no_id… |
| First-call context, peak, call count per orchestrator | `tokens_of`, `summary` | test_each_orchestrating_session_has_its_first_call_context_its_peak_and_its_calls |
| Fork flagged with context carried | `tokens_of`, `started` | test_a_session_that_began_as_a_fork_has_the_context_it_carried_over; test_a_fork_that_kept_its_parents_first_timestamp_is_still_the_fork |
| timing.jsonl gains totals; rerun keeps one line | `token_totals`, `line_for` | test_each_run_has_one_line_with_the_listed_fields_and_a_rerun_replaces_it |
| Median flag covers tokens | `token_flags` | test_a_token_total_half_again_above_its_median_is_flagged; test_the_token_median_is_over_the_last_five_runs_only; test_a_token_total_of_nothing…not_flagged |
| Page token chart, self-contained | `token_chart`, `render` | test_the_page_is_self_contained_with_a_lane_per_agent_and_every_chart; test_a_tiny_token_segment_does_not_overlap_the_next |
| Summary names biggest spenders | `biggest_spenders`, `summary` | test_the_token_summary_names_the_biggest_spenders_the_sessions_and_the_forks |
| Retro run-cost step makes biggest spender a candidate | skills/retro/SKILL.md | tests/test_trial.py test_retro_run_cost_step_makes_the_biggest_token_spender_a_candidate |

## Ticket wording made stale (draft, not posted)
"Likely to touch" lists `lookups.py` (`scan()`'s usage) — draft replacement: "`skills/retro/scripts/timing.py` reads usage itself; `lookups.py` is unchanged." Add under AC 1: "Sessions are ordered by when their own session began, so the result does not depend on the order they are passed."
