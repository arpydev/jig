import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RATCHET = os.path.join(CORE, "skills", "setup-workflow", "scripts", "ratchet.py")
CODE_SIZE = os.path.join(CORE, "scripts", "code_size.py")
PATH = os.path.expanduser("~/.local/bin") + os.pathsep + os.environ.get("PATH", "")


def rule(name):
    with open(os.path.join(CORE, ".ratchet", f"{name}.json")) as f:
        return json.load(f)


def function(name, body_lines):
    return f"def {name}():\n" + "".join(f"    x{i} = {i}\n" for i in range(body_lines - 1))


def branchy(name, branches):
    return f"def {name}(x):\n" + "".join(f"    if x == {i}:\n        return {i}\n" for i in range(branches)) + "    return -1\n"


class RepoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        os.makedirs(os.path.join(self.root, "scripts"))
        shutil.copy(CODE_SIZE, os.path.join(self.root, "scripts", "code_size.py"))

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel, text):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def run_rule(self, name):
        r = subprocess.run(rule(name)["command"], shell=True, cwd=self.root, capture_output=True, text=True,
                           env={**os.environ, "PATH": PATH})
        self.assertEqual(r.stderr.strip(), "")
        return [line for line in r.stdout.splitlines() if line.strip()]


class FileSizeRuleTest(RepoTest):
    def test_one_line_past_400_is_one_breach(self):
        self.write("src/big.py", "x = 1\n" * 401)
        self.write("src/ok.sh", "true\n" * 400)
        self.assertEqual(self.run_rule("file-size"), ["src/big.py:401"])

    def test_counts_every_line_past_the_limit_in_rust_shell_and_tests(self):
        self.write("src/lib.rs", "//\n" * 402)
        self.write("run.sh", "true\n" * 401)
        self.write("tests/test_big.py", "x = 1\n" * 401)
        self.assertEqual(sorted(self.run_rule("file-size")),
                         ["run.sh:401", "src/lib.rs:401", "src/lib.rs:402", "tests/test_big.py:401"])

    def test_skips_upstream_and_other_extensions(self):
        self.write("skills/x/upstream/big.py", "x = 1\n" * 500)
        self.write("notes.md", "x\n" * 500)
        self.assertEqual(self.run_rule("file-size"), [])


class FunctionSizeRuleTest(RepoTest):
    def test_one_line_past_50_is_one_breach(self):
        self.write("src/a.py", function("long", 51) + "\n\n" + function("fine", 50))
        self.assertEqual(self.run_rule("py-function-size"), ["src/a.py:51"])

    def test_methods_count_and_tests_and_upstream_do_not(self):
        method = "class C:\n" + "".join("    " + line + "\n" for line in function("m", 52).splitlines())
        self.write("src/c.py", method)
        self.write("tests/test_c.py", function("long", 60))
        self.write("x/upstream/u.py", function("long", 60))
        self.assertEqual(self.run_rule("py-function-size"), ["src/c.py:52", "src/c.py:53"])

    def test_a_long_function_nested_in_a_long_function_counts_each_line_once(self):
        inner = "".join("    " + line + "\n" for line in function("inner", 55).splitlines())
        outer = "def outer():\n" + inner + "    return 1\n"
        self.write("src/n.py", outer)
        lines = self.run_rule("py-function-size")
        self.assertEqual(len(lines), len(set(lines)))
        self.assertEqual(lines, [f"src/n.py:{n}" for n in range(51, 58)])

    def test_a_file_that_does_not_parse_is_skipped(self):
        self.write("src/bad.py", "def (:\n")
        self.write("src/a.py", function("long", 51))
        self.assertEqual(self.run_rule("py-function-size"), ["src/a.py:51"])


@unittest.skipUnless(shutil.which("ruff", path=PATH), "ruff is not installed")
class ComplexityRuleTest(RepoTest):
    def test_complexity_past_10_is_one_breach(self):
        self.write("src/a.py", branchy("too_many", 10) + "\n\n" + branchy("fine", 9))
        self.assertEqual(len(self.run_rule("py-complexity")), 1)
        self.assertTrue(self.run_rule("py-complexity")[0].startswith("src/a.py:1:"))

    def test_tests_are_skipped(self):
        self.write("tests/test_a.py", branchy("too_many", 12))
        self.assertEqual(self.run_rule("py-complexity"), [])


class CoreImportsHostRuleTest(RepoTest):
    def test_a_core_module_naming_hosts_is_one_breach(self):
        self.write("src/status/mod.rs", "use crate::hosts::claude;\nfn f() {}\n")
        self.write("src/hosts/mod.rs", "use crate::hosts::codex;\n")
        self.write("src/main.rs", "use crate::hosts::claude;\n")
        self.assertEqual(self.run_rule("core-imports-host"), ["src/status/mod.rs:1:use crate::hosts::claude;"])

    def test_an_aliased_or_grouped_import_and_a_mod_line_are_breaches(self):
        self.write("src/a/mod.rs", "use crate::hosts as adapter;\n")
        self.write("src/b/mod.rs", "use crate::{hosts, repo};\n")
        self.write("src/c/mod.rs", "mod hosts;\n")
        self.write("src/d/mod.rs", "// the hosts of the party\nfn f() {}\n")
        self.assertEqual(sorted(line.split(":")[0] for line in self.run_rule("core-imports-host")),
                         ["src/a/mod.rs", "src/b/mod.rs", "src/c/mod.rs"])

    def test_the_real_crate_is_clean(self):
        r = subprocess.run(rule("core-imports-host")["command"], shell=True, cwd=CORE, capture_output=True,
                           text=True)
        self.assertEqual(r.stdout, "")


class RatchetHoldsTest(RepoTest):
    def setUp(self):
        super().setUp()
        self.write("src/old.py", "x = 1\n" * 402)
        os.makedirs(os.path.join(self.root, ".ratchet"))
        r = subprocess.run([sys.executable, RATCHET, "add", "file-size", "--command", rule("file-size")["command"],
                            "--reason", "r"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def check(self):
        return subprocess.run([sys.executable, RATCHET, "check"], cwd=self.root, capture_output=True, text=True)

    def test_a_file_holding_its_count_passes(self):
        self.write("src/old.py", "y = 2\n" * 402)
        self.assertEqual(self.check().returncode, 0)

    def test_a_frozen_file_that_grows_fails(self):
        self.write("src/old.py", "x = 1\n" * 403)
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("src/old.py: 3 (allowed 2)", r.stdout)

    def test_a_new_file_with_one_breach_fails_before_git_add(self):
        self.write("src/new.py", "x = 1\n" * 401)
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("src/new.py: 1 (allowed 0)", r.stdout)


class EveryRuleRatchetsTest(RepoTest):
    """A file frozen at one breach passes holding it and fails at two, for each rule."""

    def freeze(self, name, one, two, path="src/old.py"):
        self.write(path, one)
        os.makedirs(os.path.join(self.root, ".ratchet"), exist_ok=True)
        r = subprocess.run([sys.executable, RATCHET, "add", name, "--command", rule(name)["command"],
                            "--reason", "r"], cwd=self.root, capture_output=True, text=True,
                           env={**os.environ, "PATH": PATH})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.check().returncode, 0)
        self.write(path, two)
        self.assertEqual(self.check().returncode, 1)

    def check(self):
        return subprocess.run([sys.executable, RATCHET, "check"], cwd=self.root, capture_output=True, text=True,
                              env={**os.environ, "PATH": PATH})

    def test_py_function_size(self):
        self.freeze("py-function-size", function("f", 51), function("f", 52))

    def test_py_complexity(self):
        self.freeze("py-complexity", branchy("f", 10), branchy("f", 10) + "\n\n" + branchy("g", 10))

    def test_core_imports_host(self):
        self.freeze("core-imports-host", "use crate::hosts::a;\n", "use crate::hosts::a;\nuse crate::hosts::b;\n", "src/old.rs")


BREACHES = """fn main() {
    let big: u64 = 7;
    println!("{}", truncated(big) + long() + tangled(1, 2, 3));
}

fn truncated(x: u64) -> u32 {
    x as u32
}

fn long() -> u32 {
    let mut n = 0;
""" + "    n += 1;\n" * 60 + """    n
}

fn tangled(a: u32, b: u32, c: u32) -> u32 {
    let mut n = 0;
    for i in 0..a {
        if i > b {
            n += 1;
        } else {
            n += 2;
        }
        for j in 0..b {
            if j > c && i > j {
                n += 3;
            } else if j == c {
                n += 4;
            }
            while n > 100 {
                if n % 2 == 0 {
                    n -= 3;
                } else {
                    n -= 1;
                }
            }
        }
    }
""" + "".join(f"    if n == {k} {{\n        n += {k};\n    }}\n" for k in range(5, 10)) + """    n
}
"""


@unittest.skipUnless(shutil.which("cargo"), "cargo is not installed")
class ClippyConfigTest(unittest.TestCase):
    def test_one_error_per_lint_from_the_repos_config(self):
        with open(os.path.join(CORE, "Cargo.toml")) as f:
            manifest = f.read()
        lints = manifest[manifest.index("[lints"):]
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "src"))
            with open(os.path.join(tmp, "Cargo.toml"), "w") as f:
                f.write('[package]\nname = "fixture"\nversion = "0.0.0"\nedition = "2021"\n\n' + lints)
            shutil.copy(os.path.join(CORE, "clippy.toml"), tmp)
            with open(os.path.join(tmp, "src", "main.rs"), "w") as f:
                f.write(BREACHES)
            r = subprocess.run(["cargo", "clippy", "-q", "--message-format=json"], cwd=tmp, capture_output=True,
                               text=True, env={**os.environ, "CARGO_TARGET_DIR": os.path.join(tmp, "target")})
        codes = [((m.get("message") or {}).get("code") or {}).get("code") for m in map(json.loads, r.stdout.splitlines())]
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(sorted(c for c in codes if c and c.startswith("clippy::")),
                         ["clippy::cast_possible_truncation", "clippy::cognitive_complexity", "clippy::too_many_lines"])


class CheckScriptTest(unittest.TestCase):
    def test_check_sh_runs_the_ratchet(self):
        with open(os.path.join(CORE, "scripts", "check.sh")) as f:
            self.assertIn("python3 skills/setup-workflow/scripts/ratchet.py check", f.read())


if __name__ == "__main__":
    unittest.main()
