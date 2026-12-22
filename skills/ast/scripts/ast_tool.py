#!/usr/bin/env python3
"""Find the AST tool a repository uses for one language.

Usage (run from anywhere inside the repository, or pass --repo):
  ast_tool.py find <language>      print the tool to use and exit 0: `ast.<language>` in the project
                                   settings when saved (a saved path is read from the repository
                                   root), else the repository's own tool: the nearest node_modules
                                   from where it runs up to the checkout's top, or with none there,
                                   those of every package folder below the top. Exit 2
                                   with each candidate on its own line when several are installed
                                   and none is saved; exit 3 when there is none.
                                   Either way the developer picks; save their pick
  ast_tool.py installed <language> print the repository's own tools, found as `find` does but
                                   ignoring the saved pick, one per line (nothing when there are none),
                                   so a loader can tell when one of them could replace the pick
  ast_tool.py save <language> <tool>
                                   save the developer's pick as `ast.<language>` in the project
                                   settings, so the next `find` returns it
"""
import importlib.util
import os
import subprocess
import sys


def setup_settings():
    """Load setup-workflow's settings.py as a module, so the settings format stays its own business."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),
                        "setup-workflow", "scripts", "settings.py")
    spec = importlib.util.spec_from_file_location("settings", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


settings = setup_settings()
fail = settings.fail
LOCAL = {
    "typescript": ["typescript", "ts-morph"],
    "javascript": ["typescript", "@babel/parser", "acorn"],
}


PACKAGE_DEPTH = 3
NO_TOOL = 3


class NoTool(Exception):
    """No tool for a language, or one that doesn't work; the message says why. Commands exit with NO_TOOL."""


def local(folder, language):
    found = []
    for package in LOCAL.get(language, []):
        d = os.path.join(folder, "node_modules", package)
        if os.path.isfile(os.path.join(d, "package.json")):
            found.append(d)
    return found


def package_folders(top):
    """Folders below the checkout with their own package.json, for repositories with no root workspace."""
    for folder, dirs, files in os.walk(top):
        depth = os.path.relpath(folder, top).count(os.sep) + 1
        dirs[:] = [] if depth >= PACKAGE_DEPTH else sorted(
            d for d in dirs if d != "node_modules" and not d.startswith("."))
        if folder != top and "package.json" in files:
            yield folder


def installed(start, language):
    """The nearest folder's tools from start up to the checkout's top, as Node resolves a package; else every package's."""
    top = os.path.realpath(subprocess.run(["git", "-C", start, "rev-parse", "--show-toplevel"],
                                          capture_output=True, text=True, check=True).stdout.strip())
    folder = os.path.realpath(start)
    while True:
        found = local(folder, language)
        if found or folder == top or os.path.dirname(folder) == folder:
            break
        folder = os.path.dirname(folder)
    return found or [d for p in package_folders(top) for d in local(p, language)]


def chosen(root, language):
    """The saved ast.<language>, or None when there are no settings or no such key; a broken file fails."""
    if not settings.settings_path(root):
        return None
    saved = settings.load(root).get("ast", {})
    return saved.get(language) if isinstance(saved, dict) else None


def pick(root, start, language):
    """The tool to use; with none or several, the exit `find` documents."""
    choice = chosen(root, language)
    if choice:
        in_repo = os.path.join(root, choice)
        return in_repo if os.path.exists(in_repo) else choice
    found = installed(start, language)
    if len(found) == 1:
        return found[0]
    if found:
        print("\n".join(found))
        fail(f"several {language} AST tools are installed; ask the developer which to use, then save it", 2)
    raise NoTool(f"no {language} AST tool found; suggest candidates, ask the developer to pick one, then save it")


def main(argv):
    repo = "."
    if "--repo" in argv:
        i = argv.index("--repo")
        repo = argv[i + 1]
        del argv[i:i + 2]
    root = settings.main_checkout(repo)
    if len(argv) == 2 and argv[0] == "find":
        try:
            print(pick(root, repo, argv[1].lower()))
        except NoTool as missing:
            fail(missing, NO_TOOL)
    elif len(argv) == 2 and argv[0] == "installed":
        for tool in installed(repo, argv[1].lower()):
            print(tool)
    elif len(argv) == 3 and argv[0] == "save":
        settings.save(root, settings.load(root), f"ast.{argv[1].lower()}", argv[2])
    else:
        fail(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
