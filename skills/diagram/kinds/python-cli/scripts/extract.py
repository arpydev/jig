"""Extract a Python CLI graph without importing the target.

Usage: python3 extract.py FILE [--label ID=TEXT ...]
"""
import argparse
import ast
import json
from pathlib import Path

MODE_LETTERS = {"r": "read", "w": "write", "a": "write", "x": "create"}
PATH_CONSTRUCTORS = {"Path", "pathlib.Path"}


def dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and dotted(node.value):
        return dotted(node.value) + "." + node.attr
    return None


def is_path(node, path_names):
    if isinstance(node, ast.Call):
        return dotted(node.func) in PATH_CONSTRUCTORS
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return is_path(node.left, path_names)
    return isinstance(node, ast.Name) and node.id in path_names


def path_names(function):
    names = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and is_path(node.value, names):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and (
                dotted(node.annotation) in PATH_CONSTRUCTORS or (node.value and is_path(node.value, names))):
            names.add(node.target.id)
        elif isinstance(node, ast.arg) and node.annotation and dotted(node.annotation) in PATH_CONSTRUCTORS:
            names.add(node.arg)
    return names


def mode_operations(mode):
    if not isinstance(mode, str) or not mode or set(mode) - set("rwaxbt+"):
        return []
    kinds = [MODE_LETTERS[letter] for letter in mode if letter in MODE_LETTERS]
    if len(kinds) != 1:
        return []
    if "+" in mode:
        return [kinds[0], "write" if kinds[0] == "read" else "read"]
    return kinds


def operations(call, paths):
    func = call.func
    if isinstance(func, ast.Attribute) and func.attr in ("read_text", "write_text"):
        return [func.attr.removesuffix("_text")]
    if dotted(func) in ("open", "io.open"):
        args = call.args[1:]
    elif isinstance(func, ast.Attribute) and func.attr == "open" and is_path(func.value, paths):
        args = call.args
    else:
        return []
    mode = next((k.value for k in call.keywords if k.arg == "mode"), args[0] if args else None)
    if mode is None:
        return ["read"]
    return mode_operations(mode.value) if isinstance(mode, ast.Constant) else []


def function_id(name):
    return "function:" + name if name in {"read", "write", "create"} else name


def extract(path, labels):
    tree = ast.parse(path.read_bytes(), filename=str(path))
    functions = {f.name: f for f in tree.body if isinstance(f, ast.FunctionDef)}
    if "main" not in functions:
        raise ValueError("expected a top-level main function")
    nodes = {"main": path.name}
    edges = []
    pending = ["main"]
    for name in pending:
        paths = path_names(functions[name])
        for call in ast.walk(functions[name]):
            if not isinstance(call, ast.Call):
                continue
            if isinstance(call.func, ast.Name) and call.func.id in functions:
                targets = [function_id(call.func.id)]
                if targets[0] not in nodes:
                    nodes[targets[0]] = call.func.id
                    pending.append(call.func.id)
            else:
                targets = operations(call, paths)
                nodes.update((target, target) for target in targets)
            for target in targets:
                edge = {"from": function_id(name), "to": target}
                if edge not in edges:
                    edges.append(edge)
    return {"title": path.name, "nodes": [{"id": k, "label": labels.get(k, v)} for k, v in nodes.items()],
            "edges": edges}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--label", action="append", default=[], metavar="ID=TEXT")
    args = parser.parse_args()
    for item in args.label:
        if "=" not in item:
            parser.error(f"--label {item}: expected ID=TEXT, such as --label 'read=Read log'")
    try:
        graph = extract(args.file, dict(item.split("=", 1) for item in args.label))
    except (OSError, SyntaxError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(graph))
