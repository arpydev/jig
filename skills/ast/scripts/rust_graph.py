"""Build a checkout's Rust module graph from the files extract_rust.py loaded.

SCIP gives a package's library and binaries the same symbols, so the modules come from each crate's `mod` tree,
and a symbol that several crates declare is read as its path is written: `crate` is the file's own crate, the
package's name is the library.
"""
import bisect
import os
from collections import defaultdict, namedtuple

import rust_source
from extract_rust import DESCRIPTOR, STANDARD, parse

EMPTY = {"modules": [], "dependencies": [], "unresolved": [], "unreached": []}
OWN = ("crate", "self", "super")
Crate = namedtuple("Crate", "id space library")
Module = namedtuple("Module", "id crate symbol path start end line declared cfg")


def module_symbol(raw):
    """The symbol of the module that declares `raw`, which is `raw` itself for a module."""
    parts, modules = raw.split(" ", 4), []
    for found in DESCRIPTOR.finditer(parts[4]):
        if found[4] != "/":
            break
        modules.append(found[0])
    return " ".join([*parts[:4], "".join(modules) or "crate/"])


def crate_ids(roots):
    """An id for each crate root: its package's name for the library, or for `main.rs` without one; when that is
    another crate's too, or for any other root, with the root's path."""
    named, ids = defaultdict(list), {}
    for path, file in roots:
        named[parse(file.body).package.replace("-", "_")].append(path)
    for name, paths in named.items():
        plain = [p for p in paths if os.path.basename(p) == "lib.rs"] or [p for p in paths if os.path.basename(p) == "main.rs"]
        ids.update({p: name if plain == [p] else f"{name}[{p}]" for p in paths})
    return ids


def module_file(parent, bodies):
    """Of the files that could be a module's, the one nearest its parent, as a library and a binary can each have one."""
    steps = {p: os.path.relpath(p, os.path.dirname(parent.path)).split("/") for p in bodies}
    return min(bodies, key=lambda p: (steps[p].count(".."), len(steps[p]), p))


def reads_as_outside(file, token):
    """Whether a path's first word names a crate, as `shop::` does, and not the crate the file is in."""
    raw, _ = file.resolve(token)
    return bool(raw) and raw.endswith(" crate/") and rust_source.written(token) not in OWN


def last_name(leaf):
    """The last name a `use` leaf writes: for `a::*`, a."""
    return leaf.path[-2] if leaf.glob and len(leaf.path) > 1 else leaf.path[-1]


class Text:
    """One file's tokens by position, and the names it imports from another crate."""

    def __init__(self, file):
        self.file, self.source = file, file.source
        self.tokens = file.source.tokens
        self.spots = [(t.line, t.start) for t in self.tokens]
        self.globs, self.outside, self.outside_names = set(), set(), set()
        for leaf in self.source.leaves:
            if leaf.glob:
                self.globs.add(self.index(last_name(leaf)))
            if reads_as_outside(file, leaf.path[0]):
                self.outside.update(self.index(t) for t in (*leaf.path, leaf.alias) if t)
                self.outside_names.add(rust_source.written(leaf.alias or leaf.path[-1]))

    def index(self, token):
        return bisect.bisect_left(self.spots, (token.line, token.start))

    def at(self, line, start):
        """The index of the token at a position, or of the one before it, and whether one starts right there."""
        found = bisect.bisect_right(self.spots, (line, start)) - 1
        return max(found, 0), found >= 0 and self.spots[found] == (line, start)

    def path_start(self, at):
        while at > 1 and self.tokens[at - 1].text == "::" and self.tokens[at - 2].word:
            at -= 2
        return at

    def is_outside(self, at):
        first = self.tokens[self.path_start(at)]
        return at in self.outside or rust_source.written(first) in self.outside_names or reads_as_outside(self.file, first)

    def names_module(self, at):
        """Whether a module's name is what is used here, not a step in a longer path, its declaration or a visibility."""
        after, before = rust_source.text_at(self.tokens, at + 1), rust_source.text_at(self.tokens, at - 1)
        return at in self.globs or not (after == "::" or before == "mod" or at in self.source.scopes)

    def missing(self):
        """The index and written path of each name used here that did not resolve, outside the standard library."""
        found = {self.index(last_name(leaf)): "::".join(map(rust_source.written, leaf.path)) for leaf in self.source.leaves}
        for at, token in enumerate(self.tokens):
            if token.word and at not in self.source.used and self.is_use(at, token):
                found[at] = "::".join(rust_source.written(t) for t in self.tokens[self.path_start(at):at + 1] if t.word)
        return {at: name for at, name in found.items()
                if self.file.occurrence(self.tokens[at]) is None and name.split("::")[0] not in STANDARD}

    def is_use(self, at, token):
        if rust_source.text_at(self.tokens, at - 1) == "::":
            return rust_source.text_at(self.tokens, at + 1) != "::" or rust_source.text_at(self.tokens, at + 2) == "<"
        name = rust_source.written(token)
        return rust_source.is_call(self.source, at) and name not in rust_source.KEYWORDS and not name[0].isupper()


def either(conditions):
    """The condition under which any use on one line applies: None as soon as one of them always does."""
    known = list(dict.fromkeys(conditions))
    if None in known:
        return None
    return f"any({', '.join(known)})" if len(known) > 1 else known[0]


class Graph:
    def __init__(self, loaded):
        self.modules, self.unresolved, self.sites = [], [], defaultdict(lambda: defaultdict(list))
        self.by_symbol, self.by_path, self.declared = defaultdict(list), defaultdict(list), defaultdict(set)
        self.texts = {path: Text(file) for files in loaded for path, file in files.items()}
        roots = [(path, file) for files in loaded for path, file in files.items() if file.module == "crate"]
        ids = crate_ids(roots)
        for space, files in enumerate(loaded):
            bodies = defaultdict(list)
            for path, file in files.items():
                bodies[file.body].append(path)
                for o in file.occurrences:
                    if o["definition"]:
                        self.declared[o["symbol"]].add(path)
            for path, file in files.items():
                if path in ids:
                    crate = Crate(ids[path], space, os.path.basename(path) == "lib.rs")
                    self.add(Module(crate.id, crate, file.body, path, 0, self.length(path), 1, None, None), bodies)
        self.packages = {parse(file.body).package for _, file in roots}

    def length(self, path):
        return len(self.texts[path].tokens)

    def add(self, module, bodies):
        self.modules.append(module)
        self.by_symbol[module.symbol].append(module)
        self.by_path[module.path].append(module)
        text, at = self.texts[module.path], module.start
        for item in text.source.items:
            if item.keyword == "mod" and at <= item.at < module.end:
                at = self.add_child(module, text, item, bodies)

    def add_child(self, parent, text, item, bodies):
        """Add the module `item` declares, or list it as unresolved. Returns where its parent's own code goes on."""
        raw, _ = text.file.resolve(item.name)
        cfg, name, line = rust_source.condition(text.source, item.at), rust_source.written(item.name), item.name.line + 1
        inline = rust_source.text_at(text.tokens, item.at + 1) == "{"
        if not raw or not (inline or bodies[raw]):
            self.unresolved.append(self.gap(parent, name, line, cfg))
            return item.at
        end = rust_source.closing(text.tokens, item.at + 1) if inline else item.at
        path = parent.path if inline else module_file(parent, bodies[raw])
        span = (item.at + 1, end, line) if inline else (0, self.length(path), 1)
        declared = {"file": parent.path, "line": line}
        self.add(Module(f"{parent.id}::{name}", parent.crate, raw, path, *span, declared, cfg), bodies)
        return end

    def gap(self, module, name, line, cfg):
        return {"module": module.id, "name": name, "file": module.path, "line": line, "cfg": cfg}

    def around(self, path, at):
        """The innermost module at a token, once for each crate that holds the file."""
        inner = {}
        for module in self.by_path[path]:
            if module.start <= at < module.end:
                inner[module.crate] = module
        return inner.values()

    def target(self, raw, module, outside):
        """The module that declares `raw`, read from `module`; None when the checkout has none."""
        found = self.by_symbol.get(module_symbol(raw), [])
        found = [m for m in found if m.path in self.declared.get(raw, ())] or found
        return max(found, default=None, key=lambda m: (
            m.crate.space == module.crate.space, m.crate.library if outside else m.crate == module.crate, m.crate.library))

    def read(self, path):
        text = self.texts[path]
        for o in text.file.occurrences:
            symbol = parse(o["symbol"])
            if o["definition"] or not symbol or symbol.sysroot:
                continue
            at, exact = text.at(o["line"], o["start"])
            if symbol.suffix != "/" or (exact and text.names_module(at)):
                self.use(text, path, at, o)
        for at, name in text.missing().items():
            for module in self.around(path, at):
                self.unresolved.append(self.gap(module, name, text.tokens[at].line + 1, rust_source.condition(text.source, at)))

    def use(self, text, path, at, o):
        line, cfg = o["line"] + 1, rust_source.condition(text.source, at)
        for module in self.around(path, at):
            target = self.target(o["symbol"], module, text.is_outside(at))
            if target and target != module:
                self.sites[module.id, target.id][line].append(cfg)
            elif not target and parse(o["symbol"]).package in self.packages:
                self.unresolved.append(self.gap(module, rust_source.written(text.tokens[at]), line, cfg))


def build(files, loaded):
    """The graph of the Rust `files`; `loaded` holds, for each crate or workspace, its Files by path."""
    graph = Graph(loaded)
    for path in graph.by_path:
        graph.read(path)
    paths = {m.id: m.path for m in graph.modules}
    return {
        "modules": [{"id": m.id, "file": m.path, "line": m.line, "declared": m.declared, "cfg": m.cfg}
                    for m in sorted(graph.modules, key=lambda m: m.id)],
        "dependencies": [{"from": a, "to": b, "sites": [{"file": paths[a], "line": n, "cfg": either(found[n])} for n in sorted(found)]}
                         for (a, b), found in sorted(graph.sites.items())],
        "unresolved": sorted(graph.unresolved, key=lambda u: (u["file"], u["line"], u["name"], u["module"])),
        "unreached": sorted(set(files) - set(graph.by_path))}


def around(graph, module):
    """The part of a graph about one module: what it depends on, what depends on it and what it left unresolved."""
    dependencies = [d for d in graph["dependencies"] if module in (d["from"], d["to"])]
    near = {module, *(d[end] for d in dependencies for end in ("from", "to"))}
    known = any(m["id"] == module for m in graph["modules"])
    return {**graph, "modules": [m for m in graph["modules"] if known and m["id"] in near], "dependencies": dependencies,
            "unresolved": [u for u in graph["unresolved"] if u["module"] == module]}
