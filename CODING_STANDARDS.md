# Coding standards

How code in this repository should be written. The review's Standards check reads this file.

## Where a change belongs

Before proposing or writing a script, guard, check or command, in a ticket or a retro, find where it belongs (the Rust driver, a host adapter, Python or a pack) in [Where a change belongs](docs/decisions.md#where-a-change-belongs-rust-python-or-a-pack-71), and name the four things it asks of a proposal.

## Shape

- Build **deep modules**: a small public interface over a lot of behaviour. A module that only passes calls through fails the deletion test; fold it into its caller.
- Give each module its own folder (`src/<module>/mod.rs`, or a skill's `scripts/`), and keep what changes together in it.
- Keep the public interface small: expose what callers use today, and leave the rest private.
- The vocabulary (module, interface, depth, seam, adapter, leverage, locality) and the deletion test are in `skills/codebase-design/SKILL.md`.

## Tests

- Test through the public interface, at the seams the plan agreed, so a refactor that keeps behaviour keeps the tests green.
- Every new test is seen failing: before its code, or under a deliberate break (at most 10 a ticket, as `skills/implement-spec/references/tests.md` spends them). Coverage percentages are not a target.

## Limits

- Rust: Clippy's pedantic lints, a 50-line function limit and a cognitive complexity of 10 are errors (`Cargo.toml` `[lints]`, `clippy.toml`).
- The ratchet in `.ratchet/` holds file size (Python, Rust, shell), Python function size and complexity, comments, and that only `src/hosts/` and `src/main.rs` name a host; a file's count can only go down, and a new file starts at zero.
- `scripts/check.sh` runs both.
