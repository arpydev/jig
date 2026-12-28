# Call tree

Draws every function one starting function reaches, across files, grouped by the file each is in. Back to [the skill](../../../SKILL.md).

## Get the compiler

The kind bundles no TypeScript and needs the full compiler, because following an import means resolving symbols across files. Get it the same way as the [status flow](../../status-flow/references/status-flow.md#get-the-compiler) kind: the `ast` lookup, or a TypeScript folder with the JS API passed with `--typescript <path>` (exit 3 says which).

## Extract

```
node ~/.claude/skills/diagram/kinds/call-tree/scripts/extract.mjs <file.ts> --function <name> [--typescript <path>] [--out <graph.json>]
```

`--function` names a function, an arrow function held in a `const`, or a method as `Class.method`, declared in that file. The nearest `tsconfig.json` above the file sets the compiler options and the root that node ids are relative to; without one, the file's folder is the root.

- **Nodes**: each function reached, with the id `<file>#<name>` and the name as its label, in a group per file.
- **Packages**: a call into `node_modules` is a leaf in a group named after the package, and is not followed.
- **React components**: a component rendered as a tag (`<Row />`), under a condition or not, is a node like a called function and is followed to what it renders and calls. A class component is followed through its `render` method and named after it (`Old.render`). A package's component is a leaf, named as the package's types declare it (`Text`, `Card.Section`), or as the file imports it when that is an unnamed default. Its node carries `"component": true`.
- **Components left out**: one passed in as a prop, one picked while the page runs (`const Picked = open ? A : B`, or any `let`), and one passed as a value and not as a tag (a router's `component: Page`). So is any of the project's own that isn't a named function, a function held directly in a `const`, or a class with its own `render` method: one wrapped or built with a call (`memo`, `forwardRef`, `lazy`, a context's `Provider`), cast to a type, kept on another component or in an object, or exported as an unnamed arrow function. To see inside one, extract from it with `--function` where it has a function of its own. A package's components are also missing when its types aren't installed, and components imported through a path alias when only a referenced `tsconfig` sets it.
- **Same name twice in one file**: two functions or components of one name in one file share a node, and only the first is followed.
- **Left out**: the language's built-ins (`console.log`, `Array.map`), and calls the compiler can't resolve to a function with a body, such as a callback passed in as a parameter.
- **Recursion**: each function is followed once, so a cycle draws one edge each way and a function calling itself draws a loop edge.

Exit 2 means the file, the arguments or the function name don't hold together. Without `--out`, the graph file goes to stdout.

## Check a change

Extract from the same function before and after the change, then run the skill's `compare.mjs` on the two files: each call added or removed shows as one `extra` or `missing` edge.

For a page, start from the component that changes and name every component the plan adds, a package's included: at the proof checkpoint an unplanned helper function passes, but an unplanned component fails.
