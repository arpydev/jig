"""Build a checkout's Rust module graph from the files extract_rust.py loaded.

SCIP gives a package's library and binaries the same symbols, so the modules come from each crate's `mod` tree,
and a symbol that several crates declare is read as Rust resolves the name written there: through the module's own
imports and items, then its globs, and through re-exports, to the crate that declares it.
"""
import bisect
import os
from collections import Counter, defaultdict, namedtuple

import rust_source
from extract_rust import DESCRIPTOR, STANDARD, parse

EMPTY = {"modules": [], "dependencies": [], "unresolved": [], "unreached": []}
NOT_CHECKED = ["lowercase names used alone", "fields", "macro calls", "names in attributes", "standard prelude names"]
OWN = ("crate", "self", "super")
PRELUDE = {"Self", "Some", "None", "Ok", "Err", "Option", "Result", "Vec", "Box", "String", "Default", "Clone", "Copy", "Send",
           "Sync", "Sized", "Drop", "Fn", "FnMut", "FnOnce", "AsRef", "AsMut", "Into", "From", "TryFrom", "TryInto",
           "Iterator", "IntoIterator", "Extend", "DoubleEndedIterator", "ExactSizeIterator", "FromIterator", "PartialEq",
           "Eq", "PartialOrd", "Ord", "ToOwned", "ToString"}
Crate = namedtuple("Crate", "id space library")
Module = namedtuple("Module", "id crate symbol path start end line declared cfg folder built")
Child = namedtuple("Child", "item symbol name cfg inline files path built")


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


def written_files(parent, given, name):
    """The files a `mod` line without a body can mean: those its attributes give, and, unless one always applies, the two
    Rust looks for."""
    folder = parent.folder if parent.start else os.path.dirname(parent.path)
    beside = [os.path.join(parent.folder, f"{name}.rs"), os.path.join(parent.folder, name, "mod.rs")]
    return [os.path.normpath(os.path.join(folder, g)) for g in given if g] + (beside if None in given else [])


def child_folder(parent, child):
    """The folder a module's own `mod` lines look in."""
    own = os.path.join(parent.folder, child.name)
    return own if child.inline or child.path == f"{own}.rs" else os.path.dirname(child.path)


def child_names(children, path):
    """Each child's name, with what tells it apart when a sibling has it too: its condition, or else its line."""
    counts = Counter((c.name, c.cfg) for c in children)
    shared = Counter(c.name for c in children)
    for child in children:
        apart = child.cfg if counts[child.name, child.cfg] == 1 else f"{path}:{child.item.name.line + 1}"
        yield f"{child.name}[{apart}]" if apart and shared[child.name] > 1 else child.name


def reads_as_outside(file, token):
    """Whether a path's first word names a crate, as `shop::` does, and not the crate the file is in."""
    raw, _ = file.resolve(token)
    return bool(raw) and raw.endswith(" crate/") and rust_source.written(token) not in OWN


def last_name(leaf):
    """The last name a `use` leaf writes: for `a::*`, a."""
    return leaf.path[-2] if leaf.glob and len(leaf.path) > 1 else leaf.path[-1]


def own_name(leaf):
    """The token that names what a `use` leaf without a glob brings in: for `a::{self}`, a."""
    return leaf.path[-2] if len(leaf.path) > 1 and leaf.path[-1].text == "self" else leaf.path[-1]


class Text:
    """One file's tokens by position, the path each name in a `use` ends, and the names it imports from another crate."""

    def __init__(self, file):
        self.file, self.source = file, file.source
        self.tokens = file.source.tokens
        self.spots = [(t.line, t.start) for t in self.tokens]
        self.names, self.parameters = {item.at for item in self.source.items}, rust_source.type_parameters(self.source)
        self.globs, self.leaf_paths, self.outside_names = set(), {}, set()
        for leaf in self.source.leaves:
            if leaf.glob:
                self.globs.add(self.index(last_name(leaf)))
            self.leaf_paths.update({self.index(t): leaf.path[:n] for n, t in enumerate(leaf.path, 1)})
            if leaf.alias:
                self.leaf_paths[self.index(leaf.alias)] = leaf.path
            if reads_as_outside(file, leaf.path[0]):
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

    def path(self, at):
        """The path's tokens up to the one at `at`; empty after a value or a type, as in `thing.run` and `Vec::<u8>::new`."""
        start = self.path_start(at)
        before = rust_source.text_at(self.tokens, start - 2) + rust_source.text_at(self.tokens, start - 1)
        if before == ">::" or before.endswith("."):
            return []
        return self.leaf_paths.get(at) or self.tokens[start:at + 1:2]

    def is_outside(self, at):
        first = self.leaf_paths.get(at, [self.tokens[self.path_start(at)]])[0]
        return rust_source.written(first) in self.outside_names or reads_as_outside(self.file, first)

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
        if name[0].isupper():
            return self.stands_alone(at, name)
        return rust_source.is_call(self.source, at) and name not in rust_source.KEYWORDS

    def stands_alone(self, at, name):
        """Whether a capitalised name is a use of its own: not a declaration, a macro's variable, a type parameter, a step
        in a longer path or in every program's scope."""
        declared = at in self.names or any(start <= at < end and name in names for start, end, names in self.parameters)
        path = rust_source.text_at(self.tokens, at + 1) == "::" and rust_source.text_at(self.tokens, at + 2) != "<"
        return not (declared or path or name in PRELUDE or rust_source.text_at(self.tokens, at - 1) == "$")


def either(conditions):
    """The condition under which any use on one line applies: None as soon as one of them always does."""
    known = list(dict.fromkeys(conditions))
    if None in known:
        return None
    return f"any({', '.join(known)})" if len(known) > 1 else known[0]


def add_new(found, more):
    """Add what `found` lacks, so modules that glob each other don't multiply their answers."""
    found.extend(meant for meant in more if meant not in found)


class Graph:
    def __init__(self, loaded, unread):
        self.modules, self.unresolved, self.sites = [], [], defaultdict(lambda: defaultdict(list))
        self.by_symbol, self.by_path, self.declared = defaultdict(list), defaultdict(list), defaultdict(set)
        self.inside, self.unread = defaultdict(list), unread
        self.texts = {path: Text(file) for files in [*loaded, unread] for path, file in files.items()}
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
                    root = Module(crate.id, crate, file.body, path, 0, self.length(path), 1, None, None,
                                  os.path.dirname(path), True)
                    self.add(root, root, root, bodies)
        self.packages = {parse(file.body).package for _, file in roots}
        self.imports = defaultdict(list)
        for path, text in self.texts.items():
            self.fill_scopes(path, text)

    def fill_scopes(self, path, text):
        """Note, for each module in a file, its `use` leaves and the items it declares, each with its symbol."""
        for leaf in text.source.leaves:
            for module in self.around(path, text.index(leaf.path[0])):
                self.imports[module.id].append(leaf)
        for item in text.source.items:
            raw, symbol = text.file.resolve(item.name)
            for module in self.around(path, item.at) if symbol and item.keyword != "mod" else ():
                if module_symbol(raw) == module.symbol and symbol.name == rust_source.written(item.name):
                    self.inside[module.id, symbol.name].append((module, raw))

    def length(self, path):
        return len(self.texts[path].tokens)

    def add(self, module, parent, root, bodies):
        self.modules.append(module)
        for name, meant in zip(OWN, (root, module, parent)):
            self.inside[module.id, name].append((meant, meant.symbol))
        self.by_symbol[module.symbol].append(module)
        self.by_path[module.path].append(module)
        text, at, children = self.texts[module.path], module.start, []
        for item in text.source.items:
            if item.keyword == "mod" and at <= item.at < module.end:
                child = self.child(module, text, item, bodies)
                children.append(child)
                at = rust_source.closing(text.tokens, item.at + 1) if child.inline and child.symbol else item.at
        children = list(self.placed(module, children, bodies))
        for child, name in zip(children, child_names(children, module.path)):
            self.add_child(module, root, child, name, bodies)

    def child(self, parent, text, item, bodies):
        """What `item` declares, with the files it can mean and the one of them the tool read as its body."""
        found, name = text.file.occurrence(item.name), rust_source.written(item.name)
        raw, _ = text.file.resolve(item.name)
        cfg = rust_source.condition(text.source, item.at)
        if rust_source.text_at(text.tokens, item.at + 1) == "{":
            return Child(item, raw, name, cfg, True, [], parent.path, bool(found and found["definition"]))
        files = written_files(parent, text.source.paths[item.at], name)
        built = next((f for f in files if f in bodies[raw]), None)
        return Child(item, raw, name, cfg, False, files, built, bool(built))

    def placed(self, parent, children, bodies):
        """The children whose code is known; the others are listed as unresolved. One without a body of its own has the
        body no sibling accounts for, or else a file the tool did not read."""
        taken = {c.path for c in children}
        for child in children:
            left = [p for p in bodies[child.symbol] if p not in taken]
            path = child.path or (module_file(parent, left) if left else next((f for f in child.files if f in self.unread), None))
            if child.symbol and path:
                yield child._replace(path=path, built=child.built or bool(left))
            else:
                self.unresolved.append(self.gap(parent, child.name, child.item.name.line + 1, child.cfg))

    def add_child(self, parent, root, child, name, bodies):
        text = self.texts[parent.path]
        start, line = child.item.at + 1, child.item.name.line + 1
        span = (start, rust_source.closing(text.tokens, start), line) if child.inline else (0, self.length(child.path), 1)
        module = Module(f"{parent.id}::{name}", parent.crate, child.symbol, child.path, *span,
                        {"file": parent.path, "line": line}, child.cfg, child_folder(parent, child), child.built)
        self.inside[parent.id, child.name].append((module, module.symbol))
        self.add(module, parent, root, bodies)

    def gap(self, module, name, line, cfg):
        return {"module": module.id, "name": name, "file": module.path, "line": line, "cfg": cfg}

    def around(self, path, at):
        """The innermost module at a token, once for each crate that holds the file, or each module that is the whole file."""
        found = [m for m in self.by_path.get(path, ()) if m.start <= at < m.end]
        return [m for m in found if not any(o.crate == m.crate and o.start > m.start for o in found)]

    def lookup(self, module, name, seen):
        """What `name` can mean in `module`, in Rust's order: imports, what it declares, then globs. Each is a module with
        its own symbol, or the module that declares an item with the item's. `seen` keeps answers and ends cycles."""
        key = module.id, name
        if name in OWN or key in seen:
            return seen.get(key, self.inside[key])
        found = seen[key] = []
        for leaf in self.imports[module.id]:
            if not leaf.glob and rust_source.written(leaf.alias or own_name(leaf)) == name:
                add_new(found, self.walk(module, leaf.path, seen))
        add_new(found, self.inside[key])
        for leaf in self.imports[module.id]:
            for place, symbol in self.walk(module, leaf.path[:-1], seen) if leaf.glob else ():
                if symbol == place.symbol or f"{symbol}{name}#" in self.declared:
                    add_new(found, self.step(place, symbol, name, seen))
        return found

    def step(self, place, symbol, name, seen):
        """What `name` can mean after one of `lookup`'s answers: past a type, as in `Thing::new`, the type is meant."""
        if symbol == place.symbol:
            return self.lookup(place, name, seen)
        return [(place, symbol)] if symbol.endswith("#") else []

    def walk(self, module, path, seen):
        """What a path's tokens, written in `module`, can mean, as `lookup` gives it."""
        if not path:
            return []
        raw, _ = self.texts[module.path].file.resolve(path[0])
        found = list(self.lookup(module, rust_source.written(path[0]), seen))
        if reads_as_outside(self.texts[module.path].file, path[0]):
            found += [(m, raw) for m in self.by_symbol[raw] if m.crate.library and m.crate.space == module.crate.space]
        for token in path[1:]:
            found = [meant for place, symbol in found for meant in self.step(place, symbol, rust_source.written(token), seen)]
        return found

    def crate_meant(self, raw, module, at):
        """The crate whose `raw` the token at `at` in `module` means, None for the library. A method after a value is read
        as the one of the type or trait its name means here; a name that leads nowhere, as its path is written."""
        text = self.texts[module.path]
        path = text.path(at)
        found = self.walk(module, path, {}) if path else self.lookup(module, parse(raw).name.split(".")[0], {})
        crates = [m.crate for m, _ in found if m.symbol == module_symbol(raw)] or [m.crate for m, _ in found]
        return crates[0] if crates else None if text.is_outside(at) else module.crate

    def target(self, raw, module, at):
        """The module that declares `raw`, as the token at `at` in `module` means it; None when the checkout has none."""
        found = self.by_symbol.get(module_symbol(raw), [])
        found = [m for m in found if m.path in self.declared.get(raw, ())] or found
        crate = self.crate_meant(raw, module, at) if len(found) > 1 else None
        return max(found, default=None, key=lambda m: (
            m.crate.space == module.crate.space, m.crate == crate, m.crate.library, m.built))

    def declaring(self, raw, path, token):
        """The file of the module that declares `raw`, as `token` in the file at `path` means it. A file several crates
        hold is read as the library's. None when the module tree doesn't lead there."""
        at = self.texts[path].index(token)
        module = min(self.around(path, at), default=None, key=lambda m: (not m.crate.library, m.id))
        target = module and self.target(raw, module, at)
        return target and target.path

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
            target = self.target(o["symbol"], module, at)
            if target and target != module:
                self.sites[module.id, target.id][line].append(cfg)
            elif not target and parse(o["symbol"]).package in self.packages:
                self.unresolved.append(self.gap(module, rust_source.written(text.tokens[at]), line, cfg))


def build(files, loaded, unread):
    """Each of the Rust `files`' entries, and their graph; `loaded` holds, for each crate or workspace, its Files by path,
    and `unread` the Files no crate's analysis holds."""
    graph = Graph(loaded, unread)
    entries = {path: graph.texts[path].file.read(graph.declaring) for path in files}
    for path in graph.by_path:
        graph.read(path)
    paths = {m.id: m.path for m in graph.modules}
    return entries, {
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
