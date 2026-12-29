"""What Cargo builds each crate root for: only tests, or a build script, read from its package's manifest."""
import os
import tomllib

TEST_FOLDERS = ("tests", "benches")


def package_of(checkout, path):
    """The folder of the manifest nearest above `path`, and that manifest."""
    folder = os.path.dirname(path)
    while True:
        manifest = os.path.join(checkout, folder, "Cargo.toml")
        if os.path.exists(manifest) or not folder:
            break
        folder = os.path.dirname(folder)
    try:
        with open(manifest, "rb") as f:
            return folder, tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        return folder, {}


def paths(manifest, *kinds):
    return {os.path.normpath(t["path"]) for kind in kinds for t in manifest.get(kind, []) if "path" in t}


def targets(checkout, modules):
    """The ids of the crates built only for tests, and of the build scripts."""
    tests, scripts = [], []
    for module in modules:
        if "::" in module["id"]:
            continue
        folder, manifest = package_of(checkout, module["file"])
        path = os.path.relpath(module["file"], folder or ".")
        product = paths(manifest, "bin", "example") | paths({"lib": [manifest.get("lib", {})]}, "lib")
        built = manifest.get("package", {}).get("build", True)
        built = "build.rs" if built is True else built
        if isinstance(built, str) and path == os.path.normpath(built):
            scripts.append(module["id"])
        elif path in paths(manifest, "test", "bench") or (path.split(os.sep)[0] in TEST_FOLDERS and path not in product):
            tests.append(module["id"])
    return tests, scripts
