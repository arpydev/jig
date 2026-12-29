"""Tests for what the rust-modules plan and proof check, refuse and leave unverified at their edges."""
import json
import os
import unittest

from test_diagram import needs_node, node
from test_rust_modules import ADD_STOCK, SCRIPT, STOCK, PlannedRepo

FORM_FEED = "\x0c"


class EdgeRepo(PlannedRepo):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        needs_node()

    def on_base(self):
        """Commit the checkout as it is and make it the base the branch starts from."""
        self.commit()
        self.git("branch", "-f", "main", "HEAD")

    def change(self, name, key, value):
        record = dict(self.read(name), **{key: value})
        with open(self.path(name), "w", encoding="utf-8") as f:
            json.dump(record, f)

    def old_settings(self, name):
        self.change(name, "analysis", dict(self.read(name)["analysis"], version="rust-analyzer 0.1"))

    def moved_base(self, path, text):
        self.git("switch", "-q", "main")
        self.write(path, text)
        self.commit()
        self.git("switch", "-q", "work")
        self.git("rebase", "-q", "main")

    def make(self, *folders):
        for folder in folders:
            os.makedirs(os.path.join(self.root, folder), exist_ok=True)

    def said(self):
        r = node("compare.mjs", self.path("plan"), self.path("proof"))
        self.assertIn(r.returncode, (0, 1), r.stderr)
        return r.stdout

    def refused(self, changes, *said):
        r = self.plan(changes)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertNotIn("Traceback", r.stderr)
        for line in said:
            self.assertIn(line, r.stderr)
        self.assertFalse(os.path.exists(self.path("plan")))


class CheckedTest(EdgeRepo):
    def test_a_plan_naming_no_crate_fails_on_a_binary_added_after_it(self):
        self.planned({})
        self.make("src/bin")
        self.write("src/bin/x.rs", "fn main() {}\n")
        self.commit()
        self.prove()
        self.assertIn("extra added module shop[src/bin/x.rs]", self.said())

    def test_a_tool_changed_since_the_plan_is_unverified_after_the_base_moved_too(self):
        self.planned(ADD_STOCK)
        self.old_settings("plan")
        self.old_settings("before")
        self.add_stock()
        self.commit()
        self.moved_base("notes.md", "x\n")
        self.assertIn("settings differ", self.prove()["unverified"])

    def test_what_an_integration_test_uses_is_not_a_change(self):
        self.planned({})
        self.make("tests")
        self.write("tests/it.rs", "use shop::orders::place_order;\n\n#[test]\nfn a() {\n    place_order(&[]);\n}\n")
        self.commit()
        proof = self.prove()
        self.assertNotIn("unverified", proof)
        self.assertEqual(self.said(), "")

    def test_a_nested_crates_integration_test_is_not_a_change(self):
        self.planned({})
        self.make("vendor/tag/tests")
        self.write("vendor/tag/tests/it.rs", "#[test]\nfn a() {}\n")
        self.commit()
        self.prove()
        self.assertEqual(self.said(), "")

    def test_a_binary_declared_under_the_tests_folder_is_a_change(self):
        self.planned({})
        self.make("tests")
        self.write("tests/tool.rs", "fn main() {}\n")
        self.edit("Cargo.toml", "[dependencies]", '[[bin]]\nname = "tool"\npath = "tests/tool.rs"\n\n[dependencies]')
        self.commit()
        self.prove()
        self.assertIn("extra added module shop[tests/tool.rs]", self.said())

    def test_a_nested_build_script_does_not_claim_its_packages_files(self):
        self.make("vendor/tag/kept")
        self.write("vendor/tag/kept/loose.rs", "fn loose() {}\n")
        self.write("vendor/tag/build.rs", "fn main() {}\n")
        self.on_base()
        self.planned({})

    def test_a_given_base_that_leaves_nothing_to_compare_is_refused(self):
        self.planned({})
        self.add_stock()
        self.commit()
        r = self.index("proof", self.path("plan"), self.path("proof"), "--base", "HEAD", script=SCRIPT)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("nothing to compare", r.stderr)

    def test_modules_built_only_for_tests_are_left_out_and_others_are_not(self):
        self.planned({})
        lines = ["#[cfg(all(test, unix))]", "mod both;", "#[cfg(any(test))]", "mod only;",
                 "#[cfg(any(test, unix))]", "mod either;", "mod pricing;", ""]
        self.edit("src/lib.rs", "mod pricing;\n", "\n".join(lines))
        for name in ("both", "only", "either"):
            self.write(f"src/{name}.rs", "pub fn one() {}\n")
        self.commit()
        self.assertEqual(self.marks(self.prove())[0], {"shop::either": "added"})

    def test_a_build_script_does_not_claim_every_file_in_the_checkout(self):
        self.make("kept")
        self.write("kept/loose.rs", "fn loose() {}\n")
        self.write("build.rs", "fn main() {}\n")
        self.on_base()
        self.planned({})

    def test_every_spelling_of_the_build_script_is_one(self):
        self.make("kept")
        self.write("kept/loose.rs", "fn loose() {}\n")
        self.write("build.rs", "fn main() {}\n")
        for value in ("true", '"./build.rs"'):
            with self.subTest(build=value):
                self.edit("Cargo.toml", "[package]\n", f"[package]\nbuild = {value}\n")
                self.on_base()
                self.planned({})
                self.assertEqual(self.read("before")["graph"]["scripts"], ["shop[build.rs]"])
                self.edit("Cargo.toml", f"build = {value}\n", "")

    def test_the_crates_list_narrows_what_is_checked(self):
        self.planned({"crates": ["tag"]})
        self.assertEqual(self.read("plan")["crates"], ["tag"])

    def test_a_gap_in_the_new_bases_graph_is_unverified(self):
        self.planned(ADD_STOCK)
        self.add_stock()
        self.commit()
        self.moved_base("src/loose.rs", "fn loose() {}\n")
        os.remove(os.path.join(self.root, "src", "loose.rs"))
        self.commit()
        self.assertIn("src/loose.rs", self.prove()["unverified"])

    def test_a_source_link_holds_its_line_after_a_form_feed(self):
        self.planned(ADD_STOCK)
        self.add_stock()
        self.write("src/stock.rs", f"// a{FORM_FEED} b\n{STOCK}")
        self.commit()
        source = self.prove()["edges"][0]["sources"][0]
        self.assertEqual(dict(source["lines"])[source["line"]], "use crate::pricing::VAT;")


class RefusedTest(EdgeRepo):
    def test_a_misshapen_changes_file_is_refused(self):
        for changes in ([], {"modules": {"added": ["shop::stock"]}}, {"dependency": {}},
                        {"modules": {"add": "shop::stock"}}, {"modules": None}, {"crates": "shop"},
                        {"dependencies": {"add": ["shop::orders -> tag"]}},
                        {"dependencies": {"add": [["shop::orders"]]}}):
            with self.subTest(changes=changes):
                self.refused(changes, "changes file")

    def test_changes_that_can_never_match_are_refused(self):
        self.refused({"modules": {"add": ["shop::deep::er"]},
                      "dependencies": {"add": [["shop::orders", "shop::orders"]]}},
                     "module shop::deep::er: shop::deep is neither in the code nor added",
                     "dependency shop::orders -> shop::orders: a module can't depend on itself")

    def test_a_dependency_that_exists_or_leads_to_no_module_is_refused(self):
        self.refused({"dependencies": {"add": [["shop::orders", "tag"], ["shop::orders", "shop::ghost"]]}},
                     "dependency shop::orders -> tag already exists", "shop::ghost is neither in the code nor added")

    def test_a_crate_that_cannot_be_read_in_full_is_refused(self):
        self.write("src/loose.rs", "fn loose() {}\n")
        self.on_base()
        self.refused(ADD_STOCK, "a checked crate can't be fully read")

    def test_a_base_that_cannot_be_read_is_refused(self):
        self.save_tool("no-such-analyzer")
        self.on_base()
        self.refused(ADD_STOCK, "can't read the code", "no-such-analyzer")

    def test_an_uncommitted_cargo_file_is_refused(self):
        self.edit("Cargo.toml", "[", "\n[")
        self.refused(ADD_STOCK, "Cargo.toml")

    def test_a_proof_refuses_uncommitted_rust_files(self):
        self.planned(ADD_STOCK)
        self.add_stock()
        r = self.index("proof", self.path("plan"), self.path("proof"), script=SCRIPT)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("commit the Rust and Cargo files first", r.stderr)

    def test_a_proof_of_another_kinds_plan_is_refused(self):
        self.planned({})
        self.change("plan", "kind", "python-cli")
        r = self.index("proof", self.path("plan"), self.path("proof"), script=SCRIPT)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("not a rust-modules plan", r.stderr)

    def test_another_kinds_proof_never_matches_a_rust_modules_plan(self):
        self.planned({})
        with open(self.path("proof"), "w", encoding="utf-8") as f:
            json.dump({"kind": "python-cli", "title": "t", "nodes": [], "edges": []}, f)
        self.assertIn("different kinds", self.said())


class SavedTest(EdgeRepo):
    def test_a_replan_reads_the_base_again_when_the_tool_changed(self):
        self.planned(ADD_STOCK)
        taken = self.read("before")["analysis"]["version"]
        self.old_settings("before")
        self.planned(ADD_STOCK)
        self.assertEqual(self.read("before")["analysis"]["version"], taken)

    def test_the_base_is_origin_head_when_none_is_given(self):
        self.git("update-ref", "refs/remotes/origin/trunk", "main")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
        listed = os.path.join(self.runs, "changes.json")
        with open(listed, "w", encoding="utf-8") as f:
            json.dump(ADD_STOCK, f)
        r = self.index("plan", listed, self.path("plan"), script=SCRIPT)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read("plan")["base"], "origin/trunk")


if __name__ == "__main__":
    unittest.main()
