"""Index a checkout's Rust files from rust-analyzer's SCIP export, in the code index's entry shape.

SCIP says which declaration each name resolves to; rust_source.py says how the name is used there (called,
imported, exported). A name rust-analyzer leaves unresolved is kept as written, with `symbol` null.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict, namedtuple

import ast_tool
import rust_source
import scip

FIELD = 15
SYSROOT = "https://github.com/rust-lang/rust/"
STANDARD = ("std", "core", "alloc", "proc_macro", "test")
NO_PLACE = {"from": None, "package": None}
SETTINGS = {"cargo": {"targetDir": True, "features": [], "noDefaultFeatures": False}, "cfg": {"setTest": True}}
CONFIGURATION = {"platform": f"{os.uname().sysname} {os.uname().machine}", "settings": SETTINGS}
DESCRIPTOR = re.compile(r"\[(`(?:[^`]|``)*`|[^\]]*)\]|\((`(?:[^`]|``)*`|[^)]*)\)|(`(?:[^`]|``)*`|[\w+$-]+)(\(\w*\)\.|[/#.:!])")
Symbol = namedtuple("Symbol", "package sysroot name suffix")
TARGET = re.compile(r"^(?:lib|proc-macro|custom-build|(?:bin|example|test|bench)/(?:`(?:[^`]|``)*`|[^/]*))/")


def fail(message):
    raise ast_tool.NoTool(f"code_index.py: {message}")


def run(command):
    """The tool's result, with Cargo's colours off so `reason` can read its errors."""
    try:
        return subprocess.run(command, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL,
                              env={**os.environ, "CARGO_TERM_COLOR": "never"})
    except OSError as error:
        fail(f"{command[0]} could not run: {error.strerror}")


def tool_command(root):
    tool = ast_tool.pick(ast_tool.settings.main_checkout(root), root, "rust")
    command = [tool] if os.path.isfile(tool) else shlex.split(tool)
    if not shutil.which(command[0]):
        fail(f"{tool} is not installed or not on PATH; install it (rustup component add rust-analyzer rust-src), "
             "or ask the developer to pick another tool, then save it")
    return command


def analysis(root):
    """What decides an answer besides the sources: the tool, its version (None when it won't say), the machine and settings."""
    command = tool_command(root)
    r = run([*command, "--version"])
    return {"tool": shlex.join(command), "version": None if r.returncode else r.stdout.strip(), **CONFIGURATION}


def reason(stderr):
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    return next((line for line in lines if line.lower().startswith("error")), lines[-1] if lines else "no message")


def analyze(command, folder):
    """The SCIP documents of the crate or workspace in `folder`."""
    with tempfile.TemporaryDirectory() as tmp:
        out, config = os.path.join(tmp, "index.scip"), os.path.join(tmp, "config.json")
        with open(config, "w", encoding="utf-8") as f:
            json.dump(SETTINGS, f)
        r = run([*command, "scip", folder, "--output", out, "--config-path", config])
        if r.returncode:
            fail(f"{command[0]} failed on {folder}: {reason(r.stderr)}")
        try:
            with open(out, "rb") as f:
                return without_targets(scip.decode(f.read()))
        except (FileNotFoundError, ValueError):
            fail(f"{command[0]} wrote no SCIP index for {folder}: {reason(r.stderr)}")


def without_targets(documents):
    """The documents with each symbol as rust-analyzer wrote it before 1.101, which put the build target first
    (`lib/run().`, `bin/shop/run().`). Only the older form names a crate's root `crate/`."""
    def older(raw):
        *package, path = raw.split(" ", 4)
        return " ".join([*package, TARGET.sub("", path, count=1) or "crate/"]) if len(package) == 4 else raw

    if any(raw.endswith(" crate/") for d in documents for raw in d["symbols"]):
        return documents
    return [{**d, "occurrences": [{**o, "symbol": older(o["symbol"])} for o in d["occurrences"]],
             "symbols": {older(raw): about for raw, about in d["symbols"].items()}} for d in documents]


def workspaces(root, files, manifests):
    """For each crate or workspace, its files' SCIP documents by path from the checkout's top. Two may hold crates of the
    same name, so their symbols stay apart. A manifest whose files an outer one covers is skipped."""
    covered, command = set(), tool_command(root)
    for manifest in sorted(manifests, key=lambda m: (m.count("/"), m)):
        folder = os.path.dirname(manifest)
        inside = {f for f in files if not folder or f.startswith(folder + "/")}
        if not inside - covered:
            continue
        print(f"code index: running rust-analyzer on {folder or 'the checkout'}", file=sys.stderr)
        found = {os.path.normpath(os.path.join(folder, d["path"])): d for d in analyze(command, os.path.join(root, folder))}
        found = {path: document for path, document in found.items() if path in files - covered}
        covered |= set(found)
        yield found


def bare(name):
    """The type a SCIP owner names: `Result<T, E>` is Result, `&mut T` is T."""
    words = re.findall(r"(?<!')\b[^\W\d]\w*", name.split("<")[0])
    kept = [w for w in words if w not in ("mut", "dyn", "const")]
    return kept[-1] if kept else name.strip("`")


def parse(symbol):
    """A SCIP symbol's package and its name as the index gives it (Type.method), or None for a local one."""
    parts = symbol.split(" ", 4)
    if len(parts) < 5:
        return None
    path = [(m[1], m[3], m[4]) for m in DESCRIPTOR.finditer(parts[4])]
    if not path or path[-1][2] is None:
        return None
    _, name, suffix = path[-1]
    name, owner, before = name.strip("`"), None, path[:-1]
    while before and before[-1][0] is not None:
        owner = before.pop()[0]
    if owner is None and before and before[-1][2] == "#":
        owner = before[-1][1]
    return Symbol(parts[2], parts[3].startswith(SYSROOT), f"{bare(owner)}.{name}" if owner else name, suffix)


class Names:
    """Where every symbol of one crate or workspace is declared."""

    def __init__(self, found):
        self.files, self.packages = defaultdict(list), set()
        for path in sorted(found, key=lambda p: (os.path.basename(p) != "lib.rs", p)):
            for o in found[path]["occurrences"]:
                symbol = parse(o["symbol"])
                if symbol and o["definition"]:
                    self.files[o["symbol"]].append(path)
                    self.packages.add(symbol.package)

    def place(self, raw, here, token, declaring):
        """Where `raw` is declared. A library and binary of one package share symbols, so of several files the one
        `declaring` reads from the module tree is meant, unless this file declares the name itself."""
        files, symbol = self.files.get(raw, []), parse(raw)
        if here in files and symbol.name != "crate":
            return {"from": here, "package": None}
        if files:
            meant = declaring(raw, here, token) if len(files) > 1 else None
            return {"from": meant if meant in files else files[0], "package": None}
        if symbol.sysroot:
            word = rust_source.written(token)
            return {"from": None, "package": word if word in STANDARD else "std"}
        return {"from": None, "package": None if symbol.package in self.packages else symbol.package}


class File:
    """One file's entries: its tokens joined to its SCIP occurrences by position."""

    def __init__(self, path, data, document, names):
        self.path, self.names = path, names
        self.source = rust_source.read(data)
        self.kinds = document["symbols"]
        self.occurrences = document["occurrences"]
        self.module = self.body = None
        self.at = {}
        for o in document["occurrences"]:
            self.note(o)
        self.entries, self.declaring = [], None

    def note(self, o):
        symbol = parse(o["symbol"])
        if o["definition"] and symbol and symbol.suffix == "/" and (o["line"], o["start"]) == (0, 0):
            self.module, self.body = symbol.name, o["symbol"]
        else:
            key = (o["line"], o["start"], o["end"])
            if key not in self.at or o["definition"]:
                self.at[key] = o

    def occurrence(self, token):
        return self.at.get((token.line, token.start, token.start + len(token.text)))

    def resolve(self, token):
        """The token's raw symbol and its parsed form; (None, None) when it is local or unresolved."""
        o = self.occurrence(token)
        symbol = parse(o["symbol"]) if o else None
        return (o["symbol"], symbol) if symbol else (None, None)

    def place(self, token):
        raw, _ = self.resolve(token)
        return self.names.place(raw, self.path, token, self.declaring) if raw else NO_PLACE

    def add(self, kind, name, symbol, line, place):
        self.entries.append({"kind": kind, "name": name, "symbol": symbol, "file": self.path, "line": line + 1,
                             "from": place["from"], "package": place["package"]})

    def read(self, declaring):
        """The file's entries. `declaring(raw, path, token)` gives the file that declares a symbol several files share."""
        self.declaring = declaring
        if self.module not in (None, "crate"):
            self.add("definition", self.module, self.module, 0, {"from": self.path, "package": None})
        for leaf in self.source.leaves:
            self.add_import(leaf)
        self.add_items()
        for at, token in enumerate(self.source.tokens):
            if token.word and at not in self.source.used:
                self.add_use(at, token)
        return self.entries

    def add_import(self, leaf):
        last = leaf.path[-1]
        own = leaf.path[-2] if rust_source.written(last) == "self" and len(leaf.path) > 1 else last
        _, symbol = self.resolve(last)
        parents = leaf.path[:-1]
        of = last if not parents or (symbol and symbol.suffix == "/") else parents[-1]
        module = self.place(of)
        first = rust_source.written(leaf.path[0])
        if first in STANDARD and module["from"] is None:
            module = {"from": None, "package": first}
        name = "*" if leaf.glob else rust_source.written(own)
        found = symbol.name if symbol and not leaf.glob else None
        self.add("import", name, found, last.line, module)
        if leaf.public:
            declared = module if leaf.glob or (symbol and symbol.sysroot) else self.place(last)
            self.add("export", rust_source.written(leaf.alias) if leaf.alias else name, found, last.line, declared)

    def add_items(self):
        for item in self.source.items:
            name = rust_source.written(item.name)
            _, symbol = self.resolve(item.name)
            if self.occurrence(item.name) is None:
                self.add("definition", name, None, item.name.line, {"from": self.path, "package": None})
            if item.public:
                place = self.place(item.name) if symbol else {"from": self.path, "package": None}
                self.add("export", name, symbol.name if symbol else None, item.name.line, place)

    def add_use(self, at, token):
        o, name = self.occurrence(token), rust_source.written(token)
        if o is None:
            if rust_source.is_call(self.source, at) and name not in rust_source.KEYWORDS and not name[0].isupper():
                self.add("call", name, None, token.line, NO_PLACE)
            return
        symbol = parse(o["symbol"])
        if symbol is None or symbol.sysroot:
            return
        if o["definition"]:
            if self.kinds.get(o["symbol"], {}).get("kind") != FIELD and symbol.name.split(".")[-1] == name:
                self.add("definition", symbol.name, symbol.name, token.line, {"from": self.path, "package": None})
        elif symbol.suffix == "#" and name != "Self":
            self.add("type", name, symbol.name, token.line, self.place(token))
        elif symbol.suffix == "!" or (symbol.suffix.startswith("(") and rust_source.is_call(self.source, at)):
            self.add("call", name, symbol.name, token.line, self.place(token))


def read_file(root, path, document, names):
    with open(os.path.join(root, path), "rb") as f:
        return File(path, f.read(), document, names)


def extract(root, files, manifests):
    """Per crate or workspace its Files by path, and the Files in none. rust-analyzer reads whole crates, so a refresh
    always covers them all."""
    loaded = []
    for found in workspaces(root, set(files), manifests):
        names = Names(found)
        loaded.append({path: read_file(root, path, document, names) for path, document in found.items()})
    unloaded = {"occurrences": [], "symbols": {}}
    read = {path for found in loaded for path in found}
    return loaded, {path: read_file(root, path, unloaded, Names({})) for path in files if path not in read}
