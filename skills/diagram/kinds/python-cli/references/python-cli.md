# Python CLI

Run the extractor on a single script and save stdout as the graph file in the run directory.

```sh
python3 ~/.claude/skills/diagram/kinds/python-cli/scripts/extract.py script.py
```

Python's standard library AST reads the source without running it. The entry node is
`main`, labelled with the filename. Direct calls by name lead to other top-level
synchronous functions in the file. Branches contribute all possible calls.
Each caller and target pair appears once. The graph shows syntax, so it cannot
resolve imports, dynamic dispatch, shadowed names or receiver types. Calls inside
nested definitions count toward the enclosing function.

A file operation is a call to `open(...)`, `io.open(...)`, `.read_text()` or
`.write_text()` on any receiver, or `.open(...)` on a path receiver. A path
receiver is a `Path(...)` or `pathlib.Path(...)` call, a `/` expression whose
left side is a path receiver, or a name in the same function assigned one, or
annotated `Path` or `pathlib.Path`. Any other `.open()` (`conn.open()`,
`webbrowser.open("r")`) is not a file operation.

The mode is the `mode=` keyword, else the first argument (the second for
`open` and `io.open`). It must be a string literal of the letters `rwaxbt+`
with exactly one of `r`, `w`, `a`, `x`; `b` and `t` are ignored.

| Mode or call | Operation IDs |
|---|---|
| No mode, a mode with `r`, or `.read_text()` | `read` |
| A mode with `w` or `a`, or `.write_text()` | `write` |
| A mode with `x` | `create` |
| A mode with `+` | also `write` for `r`, also `read` otherwise |

A non-literal or other mode gives no operation. Functions use their names as IDs, with a `function:`
prefix for names that coincide with operation IDs. `--label 'read=Read log'` sets a label for an ID; a `--label`
without `=` gives exit code 2, and labels only affect existing nodes. The proof step copies the plan's labels onto the proof, so planned labels need not be repeated.
Missing files, invalid syntax and a missing top-level `main` give exit code 2.
