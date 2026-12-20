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

| Syntax | Operation ID |
|---|---|
| `open`, `io.open` or `Path.open` with literal mode `"x"` | `create` |
| Default mode, literal `"r"` or `.read_text()` | `read` |
| Literal `"w"` or `.write_text()` | `write` |

Other modes are omitted. Functions use their names as IDs, with a `function:`
prefix for names that coincide with operation IDs. Repeat `--label 'read=Read log'`
with the planned labels for the relevant IDs. Labels only affect existing nodes.
Missing files, invalid syntax and a missing top-level `main` give exit code 2.
