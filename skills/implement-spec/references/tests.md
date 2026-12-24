# Every new test must catch something real

A test only ever seen passing may just describe the code rather than guard it.

**Pick inputs that isolate the case.** Vary only what the guard depends on and keep everything else equal, so the test can't pass for another reason. Inputs copied from real data often share a prefix, suffix or whole-number part and skip the hard case. A test meant to fail for one guard shouldn't also trip another.

**Write each test before its code and show it red.** The grader looks for that failing run.

**Then break the code, at most 10 breaks a ticket.** Spend them on rules that allow, block, save or delete something, and on tests never seen failing. When more than 10 tests qualify, the cap wins and the report names the rest. A break removes what a test protects (a check, an order, a value): run the tests, restore the file and show it's identical to a backup. Where such a rule relies on what the change didn't write (effects, reset paths) or on a user sequence (change an input twice, type then switch), break that too.

**Report a break table**, one row per break with the tests that went red. Then act on two things:

- a test that stays green under a break aimed at it: delete it or make it assert something;
- a behaviour no break catches: add a test.

**Test the path users run.** At least one test runs the code the way the docs tell users to: the documented command, default flags, through the installed (symlinked) location. Test each failure the code handles too: a tool error, an empty, duplicate or reordered input, a zero or missing baseline, a step that fails half-way. If every test passes explicit flags, the default path is never proven, and that's where reviewers find the defects. When the change stores derived data (an index, cache or snapshot), test each way its source can change after the first build (a file added, edited, deleted or renamed) as well as the first build: staying fresh is the promise users rely on, and a first-build test can't break it. When the code reads a format it doesn't own (transcripts, API responses, logs, shell commands), count the shapes in a real sample before writing the parser, and build the fixtures from those shapes. Then run the code on a real input before reporting done, and quote its output in the report. Invented fixtures test the parser you imagined, not the data users have.

**Test UI as users reach it.** A UI change is accessible by default: test each new or changed control by role and accessible name, drive it by keyboard, assert where focus goes on open and on close, and render it under reduced motion. Write these first, so each goes red before the code makes it green. The component library leaves them to the caller.

A test that passes only because an older check already holds is a "must not change" test; prove it by breaking that older check.

**Scripting the breaks:** run the formatter first, then `python3 ~/.claude/skills/implement-spec/scripts/mutate.py <breaks.json> -- <test command>`. It restores each file from a backup copy (never `git checkout` or `git restore`: the file also holds your uncommitted change) and exits 1 when a break stays green or none went red. It runs the test command with its own environment, so `export PATH=…` first; an `env PATH=…` prefix on the command is split by the shell at spaces in PATH entries and the baseline reads red. A table with no red at all means the harness is broken until one break has been shown red by hand. The breaks file format and flags are in the script's opening comment.

**Keep the breaks cheap.** `mutate.py` reruns the whole command once per break, so aim it at the test file that guards the broken code. Split the breaks by test file, and leave builds and other suites out unless the break needs them.

**Keep output short.** Every line of output is re-sent on each later turn. Run tests with a terse reporter and keep the tail (`set -o pipefail; <test command> 2>&1 | tail -40`). When something fails, re-run just that file for its full output. Keep `pipefail`, or a failing run reads as a pass.
