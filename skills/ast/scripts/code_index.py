#!/usr/bin/env python3
"""Answer a code lookup from the repository's code index, refreshing it first.

Usage (run from anywhere inside the checkout, or pass --repo):
  code_index.py definition <name>   where <name> (a function, class, method as Class.method, type, constant) is declared
  code_index.py callers <name>      every call to <name>, matched on the declaration the call resolves to
  code_index.py imports <file>      what <file> imports, and from which file or package
  code_index.py exports <file>      what <file> exports, and where each export is declared
  code_index.py types <name>        every place the type <name> is used

Prints one JSON answer on stdout: the query, `status` ("found" or "not found"), `results` (entries
with file and line, shaped as references/code-index.md says) and `refresh` (whether the index was
refreshed first, and which files were reparsed or dropped). Progress goes to stderr.

The index lives at ~/.claude/code-index/<repository>.json, one per repository, shared by its
worktrees. Before every answer, each source file's content hash is compared with the stored one:
changed files are reparsed, and so are the files importing a file whose exports changed and, when
files were added, the files with an unresolved import. The first
query builds the whole index. The parser comes from `ast_tool.py find`; when it finds no single tool,
this exits with its code and message.
"""
import hashlib
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import ast_tool  # noqa: E402

settings = ast_tool.settings
EXTRACTORS = {
    "typescript": (os.path.join(HERE, "extract_typescript.mjs"), (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")),
}
CONFIGS = ("tsconfig.json",)
BY_NAME = {"definition": "definition", "callers": "call", "types": "type"}
BY_FILE = {"imports": "import", "exports": "export"}
MISSING = {"definition": "no definition of {}", "callers": "no callers of {}", "types": "no uses of the type {}",
           "imports": "no imports in {}", "exports": "no exports from {}"}


def checkout(repo):
    try:
        return os.path.realpath(subprocess.run(["git", "-C", repo, "rev-parse", "--show-toplevel"],
                                               capture_output=True, text=True, check=True).stdout.strip())
    except (subprocess.CalledProcessError, FileNotFoundError):
        settings.fail(f"not a git repository: {repo}")


def store_path(repo):
    key = re.sub(r"[^A-Za-z0-9]+", "-", os.path.realpath(settings.main_checkout(repo))).strip("-")
    return os.path.join(os.path.expanduser("~"), ".claude", "code-index", f"{key}.json")


def load(path):
    if not os.path.exists(path):
        return {"files": {}, "configs": {}}
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except ValueError:
        print("code index: the store was unreadable, rebuilding it", file=sys.stderr)
        return {"files": {}, "configs": {}}


def save(path, index):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(index, f)
    os.replace(tmp, path)


def source_files(root):
    listed = subprocess.run(["git", "-C", root, "ls-files", "-co", "--exclude-standard", "-z"],
                            capture_output=True, text=True, check=True).stdout.split("\0")
    return sorted(p for p in listed if p and "node_modules" not in p.split("/") and os.path.isfile(os.path.join(root, p)))


def digest(root, relative):
    with open(os.path.join(root, relative), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def extract(root, language, files):
    script, _ = EXTRACTORS[language]
    try:
        r = subprocess.run([settings.node_command(), script], input=json.dumps({"root": root, "files": [os.path.join(root, f) for f in files]}),
                           stdout=subprocess.PIPE, text=True)
    except FileNotFoundError:
        settings.fail("code_index.py: node is not installed or not on PATH")
    if r.returncode:
        sys.exit(r.returncode)
    return json.loads(r.stdout)


def exports_of(record):
    return sorted((e["name"], e["symbol"] or "", e["from"] or "", e["package"] or "")
                  for e in (record or {}).get("entries", []) if e["kind"] == "export")


def importers(index, files):
    return {f for f, record in index["files"].items()
            if any(e["kind"] == "import" and e["from"] in files for e in record["entries"])}


def unresolved(index):
    return {f for f, record in index["files"].items()
            if any(e["kind"] == "import" and e["from"] is None and e["package"] is None for e in record["entries"])}


def refresh(root, index):
    """Reparse the changed files and, when files were added, those with unresolved imports; then the importers
    of any file whose exports changed, until none change."""
    files = source_files(root)
    configs = {f: digest(root, f) for f in files if os.path.basename(f) in CONFIGS}
    rebuild = configs != index["configs"]
    removed = sorted(set(index["files"]) - set(files))
    gone = {f for f in removed if exports_of(index["files"][f])}
    for f in removed:
        del index["files"][f]
    reparsed = set()
    for language, (_, suffixes) in EXTRACTORS.items():
        hashes = {f: digest(root, f) for f in files if f.endswith(suffixes)}
        todo = {f for f, h in hashes.items() if rebuild or index["files"].get(f, {}).get("hash") != h}
        todo |= importers(index, gone) & set(hashes)
        if set(hashes) - set(index["files"]):
            todo |= unresolved(index) & set(hashes)
        while todo:
            print(f"code index: reparsing {len(todo)} of {len(hashes)} {language} files", file=sys.stderr)
            changed = set()
            for f, entries in extract(root, language, sorted(todo)).items():
                record = {"hash": hashes[f], "entries": entries}
                if exports_of(index["files"].get(f)) != exports_of(record):
                    changed.add(f)
                index["files"][f] = record
            reparsed |= todo
            todo = importers(index, changed) - reparsed
    index["configs"] = configs
    return {"refreshed": bool(reparsed or removed), "reparsed": sorted(reparsed), "removed": removed}


def answer(index, query, subject):
    if query in BY_FILE:
        record = index["files"].get(subject, {"entries": []})
        results = [e for e in record["entries"] if e["kind"] == BY_FILE[query]]
    else:
        results = [e for record in index["files"].values() for e in record["entries"]
                   if e["kind"] == BY_NAME[query] and (e["symbol"] or e["name"]) == subject]
    return sorted(results, key=lambda e: (e["file"], e["line"]))


def main(argv):
    repo = "."
    if "--repo" in argv:
        i = argv.index("--repo")
        repo = argv[i + 1]
        del argv[i:i + 2]
    if len(argv) != 2 or argv[0] not in {**BY_NAME, **BY_FILE}:
        settings.fail(__doc__)
    query, subject = argv
    root = checkout(repo)
    if query in BY_FILE:
        subject = os.path.relpath(os.path.realpath(os.path.join(repo, subject)), root)
    path = store_path(root)
    index = load(path)
    refreshed = refresh(root, index)
    save(path, index)
    results = answer(index, query, subject)
    missing = f"{subject} is not in the index" if query in BY_FILE and subject not in index["files"] else MISSING[query].format(subject)
    print(json.dumps({"query": query, "subject": subject, "status": "found" if results else "not found",
                      "notFound": None if results else missing,
                      "results": results, "refresh": refreshed}, indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
