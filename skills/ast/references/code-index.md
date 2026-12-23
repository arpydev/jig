# Code index

`scripts/code_index.py` answers five code lookups, and the Rust module graph (below), from a stored index of the repository's syntax trees:

| Query | Argument | Answers |
|---|---|---|
| `definition` | a name | where it is declared |
| `callers` | a name | every call that resolves to it |
| `imports` | a file | what the file imports, from which file or package |
| `exports` | a file | what the file exports, and where each export is declared |
| `types` | a type name | every place the type is used |

A method is named `Class.method`. A name query matches the declaration a site resolves to, so a call through an alias or re-export is found under the declared name. A site that doesn't resolve is matched by its name as written and carries `symbol: null`, so it may be a different declaration with the same name.

## The answer

One JSON object on stdout: `query`, `subject`, `status` (`found` or `not found`), `notFound` (what it didn't find, or `null`; for a file the index doesn't hold, that it is not in the index), `results` (entries, sorted by file and line) and `refresh` (`refreshed`, and the files `reparsed` and `removed` before answering). Progress goes to stderr.

## The entry

Every entry takes this shape, whatever the language. A new language adds only an extractor that writes it.

```json
{
  "kind": "definition | call | import | export | type",
  "name": "string",
  "symbol": "string | null",
  "file": "string",
  "line": "integer",
  "from": "string | null",
  "package": "string | null"
}
```

- `name`: the name as written at the site (an import's or export's own name; `*` for a whole-module import or re-export, and for `require("x")` or `import("x")` with a string literal).
- `symbol`: the declaration it resolves to, or `null` when it doesn't resolve.
- `file`, `line`: where the site is, relative to the checkout's top, with the first line as 1.
- `from`: the file the declaration is in (for an import, the module imported), or `null` when it is a package or doesn't resolve.
- `package`: the package or crate name when the declaration is outside the repository (in `node_modules`, a registry crate, `std`), else `null`. Package files are never indexed.

## Rust

- **Names**: a method is `Type.method`, or `Trait.method` where the trait declares it; an enum variant is `Enum.Variant`. Modules count as definitions; fields don't.
- **`callers`**: function, method and macro calls. A function passed as a value, a tuple struct or variant built with `(...)`, and anything in the standard library is left out. A call through a generic or `dyn` value resolves to the trait's method, so query `Trait.method` too.
- **`types`**: uses of a struct, enum, union, trait, type alias or variant, under any alias. `Self` and the standard library are left out.
- **`imports`**: one entry per leaf of each `use` tree. `from` is the module named before the leaf, so a re-export gives the re-exporting file.
- **`exports`**: the file's top-level `pub` (also `pub(crate)`, `pub(super)`) items and `pub use` names, and `#[macro_export]` macros. Items inside an inline module are left out.
- **A package with `lib.rs` and `main.rs`**: `crate::` is the root of the crate that declares the module, through any modules above it, and `use` of the package's name leads to the library. A call or type written with that name, as in `shop::go()`, is read as the file's own when the file declares a `go` too. A module both declare is read as the library's.
- **Not resolved**: a file or item rust-analyzer doesn't load (no `mod` for it, or switched off by `cfg`) still gives its definitions, imports and calls by name, with `symbol: null`, but no type uses.

The tool is rust-analyzer, saved as `ast.rust`: `rustup component add rust-analyzer rust-src` (without `rust-src`, standard library names and calls inside its macros don't resolve). It analyses each crate or workspace whole, running build scripts and proc macros as a build does and writing under `target/rust-analyzer`. As with a build, Cargo writes a `Cargo.lock` in a crate that has none; unless Git ignores it, it shows as a new file. Each query checks that it is there, even when nothing changed. If it is missing, fails or can't read a manifest, Rust is left out of a name query, and a file or `graph` query exits 3 with the reason.

## The Rust module graph

`graph` answers with every Rust module and what each depends on; `graph <module>` with that module, its neighbours and the dependencies in and out of it. `--repo <worktree>` picks the worktree.

```jsonc
{
  "query": "graph",
  "subject": "string | null",
  "status": "found | not found | unavailable",
  "notFound": "string | null",
  "worktree": "absolute path of the worktree's top",
  "snapshot": "hash of every Rust and Cargo file's content, committed or not, and of the Cargo files Git ignores",
  "analysis": {"tool": "string | null", "version": "string | null", "platform": "Linux x86_64", "settings": {}, "complete": "boolean", "notChecked": ["fields"], "error": "string | null"},
  "modules": [{"id": "shop::orders", "file": "src/orders.rs", "line": 1, "declared": {"file": "src/lib.rs", "line": 1}, "cfg": null}],
  "dependencies": [{"from": "shop::orders", "to": "shop::pricing", "sites": [{"file": "src/orders.rs", "line": 6, "cfg": null}]}],
  "unresolved": [{"module": "shop::orders", "name": "missing::Thing", "file": "src/orders.rs", "line": 9, "cfg": "windows"}],
  "unreached": ["src/unused.rs"],
  "refresh": {"refreshed": false, "reparsed": [], "removed": []}
}
```

- **Identity**: a module's `id` is its crate and path. The crate is its package's name for a library, or for `main.rs` when there is no library; any other crate, and any whose name another crate has too, adds its root file, as in `shop[src/main.rs]`. Modules of one name under different conditions add theirs, as in `shop::sys[unix]` and `shop::sys[windows]`; two whose conditions don't tell them apart add the file and line of their `mod` line.
- **Where**: `file` and `line` are where the module's code starts, `declared` its `mod` line (`null` for a crate root). Of alternatives, rust-analyzer reads the file of the one that is built, and a use of the name leads to that one. Another's file is still its `file`, but the names in it are all unresolved.
- **Dependencies**: an edge goes to the module that declares what is used, so a use through an alias or re-export points past it. The re-exporting module has its own edge. A `mod` line, `pub(in ...)` and the steps of a longer path are not dependencies. The standard library and packages outside the checkout are left out.
- **`cfg`**: the condition written around the place, in its own file; for several uses on one line, `any(...)` of theirs, or `null` when one always applies. rust-analyzer reads the code as built for `analysis.platform`, unless Cargo's config sets another target, with the features and tests `analysis.settings` gives: default features, tests on. It still resolves a switched-off `use`, but nothing inside a switched-off item, which is listed as unresolved.
- **`unresolved`**: imports, paths, calls, `mod` lines and capitalised names (a type, a struct literal, `Phantom(2)`, a constant) that lead nowhere, including names in a `macro_rules!` body.
- **`notChecked`**: the kinds of name that are never listed in `unresolved`, the same in every answer: a lowercase name that stands alone without a call, a field, a macro call such as `missing!()`, a name in an attribute such as `#[derive(Missing)]`, and a name the standard library puts in every file's scope, such as `Vec`.
- **`unreached`**: Rust files that are in no crate's module tree.
- **`complete`**: false when the whole graph has anything unresolved or unreached, or the tool didn't work. True says nothing about the kinds in `notChecked`: one of those can still lead nowhere. In that last case the query exits 3 with `status` `unavailable`, `error` saying why and every Rust file in `unreached`.
- **Limits**: SCIP names a library's and a binary's modules alike, so when both declare the same path, the `use` lines decide which is meant, globs and re-exports included. There, a `use` inside a function counts for its whole module, a glob counts as bringing in private names too, an item a macro declares isn't followed through a re-export or glob, and a method called on a value is read as that of the type or trait its name means in the module. A file two crates share is analysed as part of one of them. A change to a `.rs` file Git ignores, such as generated code, to a path dependency outside the checkout, or to Cargo's config in the home folder or above the checkout isn't noticed: delete the store to analyse again.

## The store

A name query refreshes every language in the repository. One whose tool is missing or not working is left out, with a line on stderr saying which and why; when none is left, it exits 3. A file query refreshes only that file's language, and exits 3 without its tool.

### Rust

One file per worktree, `~/.claude/code-index/<worktree path>.rust.json`, so parallel worktrees never overwrite each other. A changed, added or deleted `.rs` or Cargo file (its lock, config and toolchain files even when Git ignores them), another tool or tool version, or a changed script of this skill, refreshes all of it, module graph included. The file of a worktree that is gone is deleted at the next refresh.

### TypeScript and JavaScript

One file per repository, `~/.claude/code-index/<main checkout path>.json`, shared by every worktree: `files` maps each source file to its content `hash` and `entries`; `configs` holds the hash of each `tsconfig.json`. Before each answer, a file whose hash changed is reparsed, then the files importing any file whose exports changed, until no exports change. A changed `tsconfig.json` reparses everything. When files are added, the files with an unresolved relative import are reparsed too, so an import written before its file existed resolves.

A change that only alters types (a return type, a property type) leaves the exports the same, so the files importing it are not reparsed and their resolved calls and types can be stale. Edit the importer, or delete the store to rebuild it.

Each TypeScript or JavaScript file resolves through its nearest `tsconfig.json`; the compiler is the one `python3 ~/.claude/skills/ast/scripts/ast_tool.py find typescript` returns.
