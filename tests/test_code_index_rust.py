"""Tests for the code index's Rust answers: code_index.py, extract_rust.py and rust-analyzer's SCIP export."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_ast import SETTINGS
from test_code_index import CODE_INDEX, FIXTURES
from test_status_flow import run, typescript5

RUST_FILES = ["src/lib.rs", "src/main.rs", "src/orders.rs", "src/pricing.rs", "vendor/tag/src/lib.rs"]
NOTHING = {"refreshed": False, "reparsed": [], "removed": []}


class RustRepo(unittest.TestCase):
    """A throwaway git repository holding the shop crate, with rust-analyzer saved and a temporary index home."""

    shared = False

    @classmethod
    def setUpClass(cls):
        if not shutil.which("rust-analyzer"):
            if os.environ.get("CI"):
                raise AssertionError("rust-analyzer is not on PATH")
            raise unittest.SkipTest("rust-analyzer is not on PATH: rustup component add rust-analyzer rust-src")
        if cls.shared:
            cls.make_repo(cls)
            cls.addClassCleanup(cls.tmp.cleanup)

    def setUp(self):
        if not self.shared:
            self.make_repo(self)
            self.addCleanup(self.tmp.cleanup)

    @staticmethod
    def make_repo(target, tool="rust-analyzer"):
        target.tmp = tempfile.TemporaryDirectory()
        base = os.path.realpath(target.tmp.name)
        target.home = os.path.join(base, "home")
        target.root = os.path.join(base, "repo")
        os.makedirs(target.home)
        RustRepo.copy_crate(target.root)
        RustRepo.write(target, ".gitignore", "target/\n")
        RustRepo.save_tool(target, tool)
        run("git", "init", "-q", target.root)

    @staticmethod
    def copy_crate(folder):
        shutil.copytree(os.path.join(FIXTURES, "rust-shop"), folder, ignore=shutil.ignore_patterns("target"))

    def save_tool(self, tool):
        os.makedirs(os.path.join(self.root, ".claude"), exist_ok=True)
        RustRepo.write(self, ".claude/workflow.json", json.dumps(dict(SETTINGS, ast={"rust": tool})))

    def write(self, name, text):
        with open(os.path.join(self.root, name), "w", encoding="utf-8") as f:
            f.write(text)

    def edit(self, name, old, new):
        with open(os.path.join(self.root, name), encoding="utf-8") as f:
            text = f.read()
        self.assertIn(old, text)
        self.write(name, text.replace(old, new))

    def commit_and_branch(self):
        run("git", "-C", self.root, "add", "-A")
        run("git", "-C", self.root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "fixture")
        other = os.path.join(os.path.dirname(self.root), "other")
        self.assertEqual(run("git", "-C", self.root, "worktree", "add", "-q", other).returncode, 0)
        return other

    def index(self, *args, cwd=None, **env):
        real = os.path.expanduser("~")
        kept = {"CARGO_HOME": os.environ.get("CARGO_HOME", os.path.join(real, ".cargo")),
                "RUSTUP_HOME": os.environ.get("RUSTUP_HOME", os.path.join(real, ".rustup"))}
        return subprocess.run([sys.executable, CODE_INDEX, *args], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                              cwd=cwd or self.root, env={**os.environ, **kept, "HOME": self.home, **env})

    def query(self, *args, cwd=None):
        r = self.index(*args, cwd=cwd)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def places(self, answer):
        return [(e["file"], e["line"]) for e in answer["results"]]

    def rows(self, answer, *keys):
        return [tuple(e[k] for k in keys) for e in answer["results"]]


class QueryTest(RustRepo):
    """Each of the five queries answers for Rust in the entry shape TypeScript uses."""

    shared = True

    def test_a_call_through_a_use_re_export_resolves_to_its_declaration(self):
        answer = self.query("callers", "price_of")
        self.assertEqual(self.rows(answer, "name", "file", "line", "from"), [
            ("cost", "src/orders.rs", 17, "src/pricing.rs"), ("price_of", "src/orders.rs", 20, "src/pricing.rs"),
            ("price_of", "src/pricing.rs", 20, "src/pricing.rs")])

    def test_definition_gives_the_file_and_line_of_each_kind_of_item(self):
        for name, place in {"price_of": ("src/pricing.rs", 36), "Item": ("src/pricing.rs", 5), "VAT": ("src/pricing.rs", 3),
                            "Totals": ("src/orders.rs", 10), "Size.Large": ("src/pricing.rs", 11),
                            "pricing": ("src/pricing.rs", 1)}.items():
            with self.subTest(name):
                self.assertEqual(self.places(self.query("definition", name)), [place])

    def test_a_method_is_named_after_its_type_or_trait(self):
        self.assertEqual(self.places(self.query("definition", "Item.new")), [("src/pricing.rs", 25)])
        self.assertEqual(self.places(self.query("definition", "Item.price")), [("src/pricing.rs", 19)])
        self.assertEqual(self.places(self.query("definition", "Priced.price")), [("src/pricing.rs", 15)])
        self.assertEqual(self.places(self.query("callers", "Item.price")), [("src/orders.rs", 18)])

    def test_a_field_is_not_a_definition(self):
        self.assertEqual(self.query("definition", "Item.name")["status"], "not found")

    def test_a_call_inside_a_macro_is_found(self):
        self.assertEqual(self.places(self.query("callers", "place_order")), [("src/main.rs", 4), ("src/orders.rs", 30)])

    def test_a_call_into_the_standard_library_is_left_out(self):
        self.assertEqual(self.query("callers", "String.from")["status"], "not found")

    def test_imports_lists_each_leaf_of_a_use_tree_with_its_module_or_package(self):
        answer = self.query("imports", "src/orders.rs")
        self.assertEqual(self.rows(answer, "name", "line", "symbol", "from", "package"), [
            ("BTreeMap", 2, "BTreeMap", None, "std"), ("HashMap", 3, "HashMap", None, "std"),
            ("pricing", 6, "pricing", "src/pricing.rs", None), ("large", 6, "large", "src/pricing.rs", None),
            ("Priced", 6, "Priced", "src/pricing.rs", None), ("price_of", 7, "price_of", "src/lib.rs", None),
            ("Product", 7, "Item", "src/lib.rs", None), ("tag", 8, "tag", "vendor/tag/src/lib.rs", None),
            ("*", 26, None, "src/orders.rs", None)])

    def test_exports_lists_public_items_and_re_exports_with_where_each_is_declared(self):
        self.assertEqual(self.rows(self.query("exports", "src/lib.rs"), "name", "line", "symbol", "from"), [
            ("orders", 1, "orders", "src/orders.rs"), ("price_of", 4, "price_of", "src/pricing.rs"),
            ("Product", 4, "Item", "src/pricing.rs")])
        self.assertEqual(self.rows(self.query("exports", "src/pricing.rs"), "name", "line"), [
            ("VAT", 3), ("Item", 5), ("Size", 9), ("Priced", 14), ("price_of", 36), ("large", 48)])

    def test_types_finds_each_use_of_a_type_under_any_alias(self):
        self.assertEqual(self.places(self.query("types", "Item")), [
            ("src/orders.rs", 16), ("src/orders.rs", 20), ("src/pricing.rs", 18), ("src/pricing.rs", 24),
            ("src/pricing.rs", 30), ("src/pricing.rs", 36)])

    def test_every_stored_entry_has_the_typescript_keys_and_value_types(self):
        self.query("definition", "main")
        folder = os.path.join(self.home, ".claude", "code-index")
        with open(os.path.join(folder, next(n for n in os.listdir(folder) if n.endswith(".rust.json")))) as f:
            entries = [e for record in json.load(f)["files"].values() for e in record["entries"]]
        self.assertEqual({e["kind"] for e in entries}, {"definition", "call", "import", "export", "type"})
        for entry in entries:
            self.assertEqual(list(entry), ["kind", "name", "symbol", "file", "line", "from", "package"])
            self.assertTrue(entry["name"] and isinstance(entry["line"], int) and entry["line"] > 0, entry)


class EditTest(RustRepo):
    """Any change to the Rust sources or their Cargo files refreshes the index before the next answer."""

    def test_a_renamed_function_is_found_under_its_new_name_only(self):
        self.query("definition", "large")
        self.assertEqual(self.query("definition", "large")["refresh"], NOTHING)
        self.edit("src/pricing.rs", "fn large()", "fn bulk()")
        self.edit("src/orders.rs", "large", "bulk")
        answer = self.query("callers", "bulk")
        self.assertEqual(self.rows(answer, "file", "line", "symbol", "from"), [("src/orders.rs", 20, "bulk", "src/pricing.rs")])
        self.assertEqual(answer["refresh"], {"refreshed": True, "reparsed": RUST_FILES, "removed": []})
        self.assertEqual(self.query("definition", "large")["status"], "not found")

    def test_an_edit_to_one_file_updates_what_an_unedited_file_resolves_to(self):
        self.query("callers", "price_of")
        self.edit("src/lib.rs", "price_of, Item", "large as price_of, Item")
        self.assertEqual(self.places(self.query("callers", "large")), [("src/orders.rs", 17), ("src/orders.rs", 20)])

    def test_a_deleted_file_is_dropped_and_calls_to_it_stop_resolving(self):
        self.query("definition", "place_order")
        os.remove(os.path.join(self.root, "src/orders.rs"))
        answer = self.query("definition", "place_order")
        self.assertEqual((answer["status"], answer["refresh"]["removed"]), ("not found", ["src/orders.rs"]))
        self.assertEqual(self.rows(self.query("callers", "place_order"), "file", "symbol", "from"), [("src/main.rs", None, None)])

    def test_an_added_file_is_indexed(self):
        self.query("definition", "refund")
        self.write("src/refunds.rs", "pub fn refund() {}\n")
        self.edit("src/lib.rs", "mod pricing;", "mod pricing;\npub mod refunds;")
        self.assertEqual(self.rows(self.query("definition", "refund"), "file", "symbol"), [("src/refunds.rs", "refund")])

    def test_a_changed_cargo_manifest_refreshes_the_index(self):
        self.query("definition", "price_of")
        self.edit("Cargo.toml", 'version = "0.1.0"', 'version = "0.2.0"')
        self.assertTrue(self.query("definition", "price_of")["refresh"]["refreshed"])

    def test_a_file_rust_analyzer_does_not_load_is_indexed_by_the_names_written_in_it(self):
        self.write("src/windows.rs", "use std::fs;\nuse crate::pricing::VAT;\n\npub fn lock(n: u32) {\n    // unlock(n)\n"
                                     "    if (n > 0) { unlock(n) }\n}\n")
        self.assertEqual(self.rows(self.query("definition", "lock"), "file", "line", "symbol"), [("src/windows.rs", 4, None)])
        self.assertEqual(self.rows(self.query("callers", "unlock"), "line", "symbol"), [(6, None)])
        self.assertEqual(self.query("callers", "if")["status"], "not found")
        self.assertEqual(self.rows(self.query("imports", "src/windows.rs"), "name", "from", "package"), [
            ("fs", None, "std"), ("VAT", None, None)])

    def test_a_loaded_file_that_only_uses_the_standard_library_has_no_unresolved_calls(self):
        self.write("vendor/tag/src/lib.rs", "const _: u32 = u32::max(1, 2);\n")
        self.assertEqual(self.query("callers", "max")["status"], "not found")

    def test_strings_comments_lifetimes_and_macros_do_not_hide_or_invent_calls(self):
        self.write("src/main.rs", """/* outer /* inner */ real() */
#[cfg(any(unix, windows))]
macro_rules! twice { ($e:expr) => { $e + $e }; }
const RAW: &str = r#"real() " real()"#;
struct Pair<'a, 'b>(&'a str, &'b str);
pub(self) fn real<T: Default>() -> T { T::default() }
fn main() {
    let quote = '"'; let _: u32 = real::<Vec<u32>>().len() as u32; let _ = ('\\'', "\\"real()", quote, RAW);
    let handler: fn() -> u32 = real;
    let _ = twice!(handler() + 1) + real::<u32>();
    let _ = Pair("a", "b");
}
""")
        self.assertEqual(self.places(self.query("callers", "real")), [("src/main.rs", 8), ("src/main.rs", 10)])
        self.assertEqual(self.places(self.query("callers", "twice")), [("src/main.rs", 10)])
        self.assertEqual(self.query("callers", "handler")["status"], "not found")
        self.assertEqual(self.query("callers", "any")["status"], "not found")
        self.assertEqual(self.places(self.query("types", "Pair")), [("src/main.rs", 11)])
        self.assertEqual(self.query("exports", "src/main.rs")["status"], "not found")

    def test_a_crate_outside_the_checkout_is_named_as_a_package(self):
        shutil.move(os.path.join(self.root, "vendor", "tag"), os.path.join(os.path.dirname(self.root), "tag"))
        self.edit("Cargo.toml", "vendor/tag", "../tag")
        self.assertEqual(self.rows(self.query("callers", "tag"), "file", "from", "package"), [("src/orders.rs", None, "tag")])

    def test_a_corrupt_store_is_rebuilt(self):
        self.query("definition", "main")
        folder = os.path.join(self.home, ".claude", "code-index")
        for name in os.listdir(folder):
            with open(os.path.join(folder, name), "w") as f:
                f.write('{"files": ')
        self.assertEqual(self.query("definition", "main")["refresh"]["reparsed"], RUST_FILES)


class LayoutTest(RustRepo):
    """The crate can sit anywhere in the checkout, or be missing."""

    def test_crates_in_separate_folders_are_all_indexed_with_paths_from_the_checkouts_top(self):
        for folder in ("one", "two"):
            self.copy_crate(os.path.join(self.root, folder))
        shutil.rmtree(os.path.join(self.root, "src"))
        for name in ("Cargo.toml", "Cargo.lock"):
            os.remove(os.path.join(self.root, name))
        self.edit("one/vendor/tag/Cargo.toml", '"tag"', '"gift-tag"')
        for folder, path in (("one", "vendor/tag"), ("two", "../one/vendor/tag")):
            self.edit(f"{folder}/Cargo.toml", '"vendor/tag"', f'"{path}", package = "gift-tag"')
        answer = self.query("callers", "large")
        self.assertEqual(self.rows(answer, "file", "from"), [
            ("one/src/orders.rs", "one/src/pricing.rs"), ("two/src/orders.rs", "two/src/pricing.rs")])
        inside = self.query("exports", "lib.rs", cwd=os.path.join(self.root, "two", "src"))
        self.assertEqual(inside["subject"], "two/src/lib.rs")
        self.assertEqual(self.places(inside)[0], ("two/src/lib.rs", 1))
        graph = self.query("graph", "shop[two/src/lib.rs]::orders")
        self.assertEqual([(d["from"], d["to"]) for d in graph["dependencies"]], [
            ("shop[two/src/lib.rs]::orders", "gift_tag"),
            ("shop[two/src/lib.rs]::orders", "shop[two/src/lib.rs]::pricing"),
            ("shop[two/src/lib.rs]::orders::tests", "shop[two/src/lib.rs]::orders"),
            ("shop[two/src/main.rs]", "shop[two/src/lib.rs]::orders")])

    def test_a_rust_file_lookup_needs_no_typescript_tool_beside_typescript_code(self):
        self.write("page.ts", "export const page = 1;\n")
        self.assertEqual(self.query("exports", "src/lib.rs")["status"], "found")
        r = self.index("definition", "VAT")
        self.assertEqual((r.returncode, self.places(json.loads(r.stdout))), (0, [("src/pricing.rs", 3)]), r.stderr)
        self.assertRegex(r.stderr, "code index: typescript left out: .*no typescript AST tool found")


class TwoRootsTest(RustRepo):
    """In a package with lib.rs and main.rs, `crate::` is the root of the crate that declares the module."""

    shared = True

    @staticmethod
    def make_repo(target, tool="rust-analyzer"):
        RustRepo.make_repo(target, tool)
        os.makedirs(os.path.join(target.root, "src", "commands"))
        for name, text in {
                "src/lib.rs": "mod both;\npub mod orders;\npub mod pricing;\npub use pricing::{price_of, Item as Product};\npub fn greet() {}\n",
                "src/main.rs": "mod both;\nmod commands;\npub fn greet() {}\nfn main() { commands::run(); }\nmod own { use shop::greet; }\n",
                "src/both.rs": "use crate::greet;\npub fn run() { greet(); }\n",
                "src/commands.rs": "use crate::greet;\nuse shop::greet as hello;\nmod deep;\n"
                                   "pub fn run() {\n    greet();\n    hello();\n    crate::greet();\n    shop::greet();\n    deep::run();\n}\n",
                "src/commands/deep.rs": "use crate::greet;\npub fn run() { greet(); }\n"}.items():
            RustRepo.write(target, name, text)

    def test_a_module_only_main_declares_has_its_crate_paths_under_main(self):
        self.assertEqual(self.rows(self.query("imports", "src/commands.rs"), "name", "from"), [
            ("greet", "src/main.rs"), ("greet", "src/lib.rs")])
        calls = {e["line"]: e["from"] for e in self.query("callers", "greet")["results"] if e["file"] == "src/commands.rs"}
        self.assertEqual(calls, {5: "src/main.rs", 6: "src/lib.rs", 7: "src/main.rs", 8: "src/lib.rs"})

    def test_a_module_nested_below_one_only_main_declares_is_under_main_too(self):
        self.assertEqual(self.rows(self.query("imports", "src/commands/deep.rs"), "name", "from"), [("greet", "src/main.rs")])

    def test_a_module_lib_declares_has_its_crate_paths_under_lib(self):
        answer = self.query("imports", "src/orders.rs")
        self.assertEqual({e["from"] for e in answer["results"] if e["line"] == 7}, {"src/lib.rs"})

    def test_a_module_both_declare_is_under_lib(self):
        self.assertEqual(self.rows(self.query("imports", "src/both.rs"), "name", "from"), [("greet", "src/lib.rs")])
        self.assertIn(("src/both.rs", "src/lib.rs"), self.rows(self.query("callers", "greet"), "file", "from"))

    def test_main_tells_its_own_item_from_the_librarys_of_the_same_name(self):
        self.assertEqual(self.rows(self.query("exports", "src/main.rs"), "name", "from"), [("greet", "src/main.rs")])
        self.assertEqual(self.rows(self.query("imports", "src/main.rs"), "name", "from"), [("greet", "src/lib.rs")])


class ToolTest(RustRepo):
    """A missing or failing rust-analyzer exits with find's "no tool" code and one message, and stores nothing."""

    def assert_no_tool(self, r, message):
        self.assertEqual((r.returncode, r.stdout), (3, ""), r.stderr)
        self.assertIn(message, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertFalse([n for _, _, names in os.walk(os.path.join(self.home, ".claude")) for n in names if n.endswith(".rust.json")])

    def fake(self, script):
        path = os.path.join(self.home, "fake-analyzer")
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + script)
        os.chmod(path, 0o755)
        self.save_tool(path)

    def test_a_saved_tool_that_is_not_installed(self):
        self.save_tool("no-such-analyzer")
        self.assert_no_tool(self.index("definition", "main"), "no-such-analyzer is not installed or not on PATH")

    def test_no_saved_tool(self):
        os.remove(os.path.join(self.root, ".claude", "workflow.json"))
        self.assert_no_tool(self.index("definition", "main"), "no rust AST tool found")

    def test_a_tool_that_fails(self):
        self.fake(": > \"$4\"\necho 'error: not installed for the toolchain' >&2\nexit 1\n")
        self.assert_no_tool(self.index("definition", "main"), "error: not installed for the toolchain")

    def test_a_tool_that_succeeds_but_writes_no_index(self):
        self.fake("exit 0\n")
        self.assert_no_tool(self.index("definition", "main"), "wrote no SCIP index")

    def test_a_tool_that_writes_something_else(self):
        self.fake('printf "not a scip index" > "$4"\n')
        self.assert_no_tool(self.index("definition", "main"), "wrote no SCIP index")

    def test_a_manifest_cargo_cannot_read_names_cargos_error(self):
        self.edit("Cargo.toml", "[package]", "[package")
        for colour in ("never", "always"):
            with self.subTest(colour):
                self.assert_no_tool(self.index("definition", "main", CARGO_TERM_COLOR=colour), "unclosed table")

    def test_a_typescript_file_lookup_does_not_need_rust_analyzer(self):
        self.save_tool("no-such-analyzer")
        self.write("page.ts", "export const page = 1;\n")
        self.write(".gitignore", "target/\nnode_modules/\n")
        os.makedirs(os.path.join(self.root, "node_modules"))
        os.symlink(typescript5(), os.path.join(self.root, "node_modules", "typescript"))
        self.assertEqual(self.places(self.query("exports", "page.ts")), [("page.ts", 1)])
        r = self.index("definition", "page")
        self.assertEqual((r.returncode, self.places(json.loads(r.stdout))), (0, [("page.ts", 1)]), r.stderr)
        self.assertRegex(r.stderr, "code index: rust left out: .*no-such-analyzer is not installed")

    def test_a_name_lookup_with_no_working_tool_for_any_language_names_both(self):
        self.save_tool("no-such-analyzer")
        self.write("page.ts", "export const page = 1;\n")
        r = self.index("definition", "page")
        self.assert_no_tool(r, "no-such-analyzer is not installed")
        self.assertIn("no typescript AST tool found", r.stderr)


class WorktreeTest(RustRepo):
    """Each worktree keeps its own Rust results."""

    def test_two_worktrees_with_different_code_answer_for_themselves_without_refreshing_each_other(self):
        other = self.commit_and_branch()
        self.edit("../other/src/pricing.rs", "pub const VAT", "\npub const VAT")
        self.assertEqual(self.places(self.query("definition", "VAT")), [("src/pricing.rs", 3)])
        self.assertEqual(self.places(self.query("definition", "VAT", cwd=other)), [("src/pricing.rs", 4)])
        for cwd, line in ((self.root, 3), (other, 4)):
            answer = self.query("definition", "VAT", cwd=cwd)
            self.assertEqual((self.places(answer), answer["refresh"]), ([("src/pricing.rs", line)], NOTHING))

    def test_a_removed_worktrees_results_go_at_the_next_refresh(self):
        other = self.commit_and_branch()
        self.query("definition", "VAT", cwd=other)
        shutil.rmtree(other)
        self.query("definition", "VAT")
        stores = os.listdir(os.path.join(self.home, ".claude", "code-index"))
        self.assertEqual(len([s for s in stores if s.endswith(".rust.json")]), 1, stores)


if __name__ == "__main__":
    unittest.main()
