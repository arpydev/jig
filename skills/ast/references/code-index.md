# Code index

`scripts/code_index.py` answers five code lookups from a stored index of the repository's syntax trees:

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
- `package`: the package name when the declaration is in `node_modules`, else `null`. Package files are never indexed.

## The store

One file per repository, `~/.claude/code-index/<main checkout path>.json`, shared by every worktree: `files` maps each source file to its content `hash` and `entries`; `configs` holds the hash of each `tsconfig.json`. Before each answer, a file whose hash changed is reparsed, then the files importing any file whose exports changed, until no exports change. A changed `tsconfig.json` reparses everything. When files are added, the files with an unresolved relative import are reparsed too, so an import written before its file existed resolves.

A change that only alters types (a return type, a property type) leaves the exports the same, so the files importing it are not reparsed and their resolved calls and types can be stale. Edit the importer, or delete the store to rebuild it.

Each TypeScript or JavaScript file resolves through its nearest `tsconfig.json`; the compiler is the one `python3 ~/.claude/skills/ast/scripts/ast_tool.py find typescript` returns.
