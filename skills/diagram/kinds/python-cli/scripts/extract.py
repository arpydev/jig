"""Extract a Python CLI graph without importing the target.

Usage: python3 extract.py FILE [--label ID=TEXT ...]
"""
import argparse
import ast
import json
from pathlib import Path


def operation(call):
    func = call.func
    if isinstance(func, ast.Attribute):
        if func.attr != "open":
            return {"read_text": "read", "write_text": "write"}.get(func.attr)
        args = call.args[1:] if isinstance(func.value, ast.Name) and func.value.id == "io" else call.args
    elif isinstance(func, ast.Name) and func.id == "open":
        args = call.args[1:]
    else:
        return None
    mode = next((k.value for k in call.keywords if k.arg == "mode"), None)
    if mode is None and not args:
        return "read"
    literal = mode or args[0]
    if isinstance(literal, ast.Constant):
        return {"r": "read", "w": "write", "x": "create"}.get(literal.value)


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
        for call in ast.walk(functions[name]):
            if not isinstance(call, ast.Call):
                continue
            if isinstance(call.func, ast.Name) and call.func.id in functions:
                target = function_id(call.func.id)
                if target not in nodes:
                    nodes[target] = call.func.id
                    pending.append(call.func.id)
            else:
                target = operation(call)
                if not target:
                    continue
                nodes[target] = target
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
    try:
        labels = dict(item.split("=", 1) for item in args.label)
        graph = extract(args.file, labels)
    except (OSError, SyntaxError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(graph))
