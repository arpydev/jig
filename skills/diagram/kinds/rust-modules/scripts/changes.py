"""The changes list a rust-modules plan is made from: its shape, the crates it names and whether it fits the code."""

ACTIONS = (("add", "added"), ("remove", "removed"))
KINDS = ("modules", "dependencies")


def crate_of(module):
    return module.split("::")[0]


def is_name(value):
    return isinstance(value, str)


def is_pair(value):
    return isinstance(value, list) and len(value) == 2 and all(map(is_name, value))


def held(value, keys, where):
    if not isinstance(value, dict) or set(value) - set(keys):
        raise ValueError(f"changes file: {where} must be an object with only {', '.join(keys)}")
    return value


def listed_as(value, fits, where, what):
    if not isinstance(value, list) or not all(map(fits, value)):
        raise ValueError(f"changes file: {where} must be a list of {what}")
    return value


def planned(listed):
    """The changes, with every key present, and the crates listed by hand. ValueError on any other shape."""
    held(listed, (*KINDS, "crates"), "the list")
    changes = {}
    for kind in KINDS:
        actions = held(listed.get(kind, {}), [action for action, _ in ACTIONS], kind)
        fits, what = (is_pair, "[from, to] pairs") if kind == "dependencies" else (is_name, "module names")
        changes[kind] = {a: listed_as(actions.get(a, []), fits, f"{kind}.{a}", what) for a, _ in ACTIONS}
    return changes, listed_as(listed.get("crates", []), is_name, "crates", "crate names")


def keys(changes, kind, action):
    return [tuple(x) if kind == "dependencies" else x for x in changes[kind][action]]


def named_crates(changes, listed):
    named = [m for action, _ in ACTIONS for m in keys(changes, "modules", action)]
    named += [m for action, _ in ACTIONS for pair in keys(changes, "dependencies", action) for m in pair]
    return sorted({*map(crate_of, named), *listed})


def misfits(changes, modules, dependencies, unknown):
    """What in the list doesn't fit the code as it is. `unknown`: the named crates the code doesn't have."""
    added = set(changes["modules"]["add"])
    known = {*modules, *added}
    found = [f"crate {c} is not in the code" for c in unknown if c not in map(crate_of, added)]
    found += [f"module {m} already exists" for m in changes["modules"]["add"] if m in modules]
    found += [f"there is no module {m}" for m in changes["modules"]["remove"] if m not in modules]
    found += [f"module {m}: {m.rpartition('::')[0]} is neither in the code nor added"
              for m in added if "::" in m and m.rpartition("::")[0] not in known]
    for a, b in keys(changes, "dependencies", "add"):
        if a == b:
            found.append(f"dependency {a} -> {b}: a module can't depend on itself")
        if (a, b) in dependencies:
            found.append(f"dependency {a} -> {b} already exists")
        found += [f"dependency {a} -> {b}: {end} is neither in the code nor added"
                  for end in (a, b) if end not in known]
    found += [f"there is no dependency {a} -> {b}" for a, b in keys(changes, "dependencies", "remove")
              if (a, b) not in dependencies]
    return found
