# Rust modules

A change to a checkout's Rust modules and the dependencies between them, leaving out what is only built for tests, `tests/` and `benches/` targets included. It needs the `ast` skill's Rust tools, and the Rust and Cargo files committed.

The plan is a list of changes, not a graph you extract. Write it to `<runData>/runs/`:

```json
{"modules": {"add": ["shop::stock"], "remove": []},
 "dependencies": {"add": [["shop::stock", "shop::pricing"]], "remove": []},
 "crates": []}
```

Moving or renaming a module is it and each of its dependencies removed and added. The crates checked are those the list names, plus any in `crates`; a list that names none checks every crate, those added after the plan included.

In a run, `drive.py` makes and compares the graphs:

```sh
python3 ~/.claude/skills/implement-spec/scripts/drive.py diagram <run> plan <changes.json> --kind rust-modules
```

```sh
python3 ~/.claude/skills/implement-spec/scripts/drive.py diagram <run> proof --kind rust-modules
```

In a spec run, add `--ticket <ticket>` to both. `plan` refuses a list that doesn't fit the code at the base: adding what exists, removing what doesn't, or a checked crate it can't read in full. The base is `origin/HEAD`'s branch, or the integration branch in a spec run; `plan --base <ref>` names another, such as the branch a stacked one is cut from. A proof after the branch moved to a newer base compares against that base.

The proof matches only when the checked crates changed exactly as listed. It is **unverified**, with the reason, when extraction fails, the analysis settings differ from the plan's, or a checked crate has a name that leads nowhere or a Rust file no module loads. An unverified proof blocks as a mismatch does; in a single-ticket run the developer can let it through with `jig advance <ticket> <phase> --skip-diagram "<reason>"`. Code switched off for this platform leaves names that lead nowhere, so such a crate is always unverified.

A Rust or Cargo file changed after the proof makes it out of date: prove again.

Without a run, the extractor takes the two graph files itself, from inside the checkout:

```sh
python3 ~/.claude/skills/diagram/kinds/rust-modules/scripts/rust_modules.py plan <changes.json> <name>-plan.json
```

```sh
python3 ~/.claude/skills/diagram/kinds/rust-modules/scripts/rust_modules.py proof <name>-plan.json <name>-proof.json
```
