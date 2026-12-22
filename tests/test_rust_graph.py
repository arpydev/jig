"""Tests for the code index's Rust module graph: `code_index.py graph`, over the shop crate plus the rust-graph files."""
import json
import os
import shutil
import tempfile
import unittest

from test_code_index import CORE, FIXTURES
from test_code_index_rust import NOTHING, RustRepo
from test_status_flow import run

LIBRARY = ["shop", "shop::orders", "shop::orders::tests", "shop::pricing", "shop::shipping", "shop::shipping::label",
           "shop::shipping::label::paper", "shop::switches", "shop::switches::inner"]
EXTRA, MAIN = "shop[src/bin/extra.rs]", "shop[src/main.rs]"


class GraphRepo(RustRepo):
    """The shop crate with a second binary, nested modules, conditional code and names that don't resolve."""

    @staticmethod
    def make_repo(target, tool="rust-analyzer"):
        RustRepo.make_repo(target, tool)
        shutil.copytree(os.path.join(FIXTURES, "rust-graph"), target.root, dirs_exist_ok=True)
        for name, line in (("src/lib.rs", "pub mod shipping;\nmod switches;\n"), ("src/main.rs", "mod pricing;\n")):
            with open(os.path.join(target.root, name), "a", encoding="utf-8") as f:
                f.write(line)

    def edges(self, answer):
        return {(d["from"], d["to"]): [s["line"] for s in d["sites"]] for d in answer["dependencies"]}

    def line(self, root, place):
        with open(os.path.join(root, place["file"]), encoding="utf-8") as f:
            return f.read().splitlines()[place["line"] - 1]


class GraphTest(GraphRepo):
    """One analysis answers for the modules, their dependencies and what was left out."""

    shared = True

    def test_modules_have_an_identity_a_source_and_the_line_that_declares_them(self):
        modules = {m["id"]: m for m in self.query("graph")["modules"]}
        self.assertEqual(sorted(modules), sorted([*LIBRARY, EXTRA, f"{EXTRA}::orders", f"{EXTRA}::switches", f"{EXTRA}::util", MAIN, f"{MAIN}::pricing", "tag"]))
        for name, source, declared, cfg in (
                ("shop", ("src/lib.rs", 1), None, None),
                ("shop::pricing", ("src/pricing.rs", 1), ("src/lib.rs", 2), None),
                (f"{MAIN}::pricing", ("src/pricing.rs", 1), ("src/main.rs", 6), None),
                ("shop::orders::tests", ("src/orders.rs", 25), ("src/orders.rs", 25), "test"),
                ("shop::shipping::label::paper", ("src/shipping.rs", 8), ("src/shipping.rs", 8), None)):
            with self.subTest(name):
                found = modules[name]
                self.assertEqual((found["file"], found["line"]), source)
                self.assertEqual(found["declared"] and (found["declared"]["file"], found["declared"]["line"]), declared)
                self.assertEqual(found["cfg"], cfg)

    def test_a_dependency_points_at_the_module_that_declares_what_is_used(self):
        edges = self.edges(self.query("graph"))
        self.assertEqual({pair: lines for pair, lines in edges.items() if pair[0] != "shop::switches"}, {
            ("shop", "shop::pricing"): [4],
            ("shop::orders", "shop::pricing"): [6, 7, 16, 17, 18, 20],
            ("shop::orders", "tag"): [8, 18],
            ("shop::orders::tests", "shop::orders"): [26, 30],
            ("shop::shipping", "shop::orders"): [4],
            ("shop::shipping", "shop::pricing"): [2, 5, 37],
            ("shop::shipping", "shop::shipping::label"): [36],
            ("shop::shipping::label", "shop::shipping::label::paper"): [15],
            ("shop::shipping::label::paper", "shop::orders"): [10],
            ("shop::switches::inner", "shop::pricing"): [28],
            (MAIN, "shop::orders"): [1, 4],
            (EXTRA, "shop::orders"): [1, 15, 19, 21],
            (f"{EXTRA}::switches", "shop::orders"): [1],
            (f"{EXTRA}::switches", "shop::pricing"): [3, 4],
            (EXTRA, "shop::shipping"): [2, 16],
            (EXTRA, f"{EXTRA}::orders"): [14],
            (EXTRA, f"{EXTRA}::util"): [13]})

    def test_a_conditional_dependency_names_its_condition(self):
        sites = {(d["from"], d["to"]): {s["line"]: s["cfg"] for s in d["sites"]} for d in self.query("graph")["dependencies"]}
        self.assertEqual(sites["shop::shipping", "shop::pricing"], {2: "windows", 5: None, 37: None})
        both = 'any(unix, target_os = "windows"), not(feature = "off")'
        self.assertEqual(sites["shop::switches", "shop::pricing"], {
            1: None, 5: "unix", 6: None, 15: f"all({both}, debug_assertions)", 17: f"all({both}, debug_assertions)",
            19: f"all({both})", 23: None, 32: None, 35: None})
        self.assertEqual(sites["shop::switches::inner", "shop::pricing"], {28: "unix"})

    def test_what_did_not_resolve_is_listed(self):
        answer = self.query("graph")
        self.assertEqual([(u["module"], u["name"], u["file"], u["line"], u["cfg"]) for u in answer["unresolved"]], [
            ("shop::shipping", "crate::missing::Carrier", "src/shipping.rs", 3, None),
            ("shop::shipping::label", "missing::Paper", "src/shipping.rs", 14, None),
            ("shop::shipping::label", "super::Carrier", "src/shipping.rs", 14, None),
            ("shop::shipping::label", "unknown", "src/shipping.rs", 16, None),
            ("shop::shipping", "legacy", "src/shipping.rs", 24, "windows"),
            ("shop::shipping", "crate::pricing::price_of", "src/shipping.rs", 29, None),
            ("shop::shipping", "helper", "src/shipping.rs", 29, None),
            ("shop::shipping", "hidden", "src/shipping.rs", 42, None),
            ("shop::shipping", "go", "src/shipping.rs", 50, None)])
        self.assertEqual(answer["unreached"], ["src/unused.rs"])
        self.assertIs(answer["analysis"]["complete"], False)

    def test_one_module_is_answered_with_its_incoming_and_outgoing_dependencies(self):
        answer = self.query("graph", "shop::shipping")
        self.assertEqual((answer["subject"], answer["status"], answer["notFound"]), ("shop::shipping", "found", None))
        self.assertEqual(set(self.edges(answer)), {
            ("shop::shipping", "shop::orders"), ("shop::shipping", "shop::pricing"),
            ("shop::shipping", "shop::shipping::label"), (EXTRA, "shop::shipping")})
        self.assertEqual([m["id"] for m in answer["modules"]], [
            "shop::orders", "shop::pricing", "shop::shipping", "shop::shipping::label", EXTRA])
        self.assertEqual({u["module"] for u in answer["unresolved"]}, {"shop::shipping"})

    def test_an_unknown_module_is_not_found(self):
        answer = self.query("graph", "shop::nowhere")
        self.assertEqual((answer["status"], answer["notFound"], answer["modules"]),
                         ("not found", "no Rust module shop::nowhere", []))

    def test_the_answer_names_its_worktree_snapshot_and_analysis(self):
        answer = self.query("graph", "--repo", os.path.join(self.root, "src"), cwd=self.home)
        self.assertEqual((answer["query"], answer["subject"], answer["worktree"]), ("graph", None, self.root))
        self.assertRegex(answer["snapshot"], "^[0-9a-f]{64}$")
        analysis = answer["analysis"]
        self.assertEqual((analysis["tool"], analysis["settings"], analysis["error"]),
                         ("rust-analyzer", {"cargo": {"targetDir": True, "features": [], "noDefaultFeatures": False},
                                            "cfg": {"setTest": True}}, None))
        self.assertEqual(analysis["platform"], f"{os.uname().sysname} {os.uname().machine}")
        self.assertRegex(analysis["version"], r"^rust-analyzer \d")

    def test_a_missing_tool_is_an_unavailable_answer_not_an_old_one(self):
        before = self.query("graph")
        self.addCleanup(self.save_tool, "rust-analyzer")
        self.save_tool("no-such-analyzer")
        r = self.index("graph")
        self.assertEqual(r.returncode, 3)
        self.assertIn("no-such-analyzer is not installed", r.stderr)
        answer = json.loads(r.stdout)
        self.assertEqual((answer["status"], answer["modules"], answer["dependencies"]), ("unavailable", [], []))
        self.assertEqual((answer["worktree"], answer["snapshot"]), (self.root, before["snapshot"]))
        self.assertIs(answer["analysis"]["complete"], False)
        self.assertIn("no-such-analyzer is not installed", answer["analysis"]["error"])
        self.assertIn("src/lib.rs", answer["unreached"])


class ChangeTest(GraphRepo):
    """The next query follows any change, in the worktree it asks about only."""

    def test_uses_on_one_line_under_different_conditions_keep_each_condition(self):
        size, item = "crate::pricing::Size", "crate::pricing::Item"
        self.write("src/switches.rs", f'struct A {{ #[cfg(unix)] a: {size}, #[cfg(not(windows))] b: {item} }}\n'
                                      f'struct B {{ #[cfg(unix)] a: {size}, #[cfg(unix)] b: {item} }}\n'
                                      f'struct C {{ #[cfg(unix)] a: {size}, b: {item} }}\n')
        sites = {(d["from"], d["to"]): {s["line"]: s["cfg"] for s in d["sites"]} for d in self.query("graph")["dependencies"]}
        self.assertEqual(sites["shop::switches", "shop::pricing"], {1: "any(unix, not(windows))", 2: "unix", 3: None})

    def test_cargo_files_git_ignores_count_as_changes(self):
        tool = os.path.join(self.home, "analyzer")
        self.fake(tool, "1")
        self.save_tool(tool)
        self.write(".gitignore", "target/\nCargo.lock\n.cargo/\nrust-toolchain.toml\n")
        os.makedirs(os.path.join(self.root, "vendor", "tag", ".cargo"))
        os.makedirs(os.path.join(self.root, ".cargo"))
        self.query("graph")
        for name in ("Cargo.lock", ".cargo/config", ".cargo/config.toml", "rust-toolchain.toml", "vendor/tag/.cargo/config.toml"):
            with self.subTest(name=name):
                self.write(name, "# one\n")
                self.assertTrue(self.query("graph")["refresh"]["refreshed"])
                self.write(name, "# two\n")
                self.assertTrue(self.query("graph")["refresh"]["refreshed"])
                self.assertEqual(self.query("graph")["refresh"], NOTHING)

    def test_an_uncommitted_dependency_shows_in_its_own_worktree_only(self):
        other = self.commit_and_branch()
        first = self.query("graph", "shop::pricing", "--repo", other)
        self.edit("../other/src/pricing.rs", "use std::fmt;", "use std::fmt; use crate::shipping::made;")
        changed = self.query("graph", "shop::pricing", "--repo", other)
        here = self.query("graph", "shop::pricing")
        added = {("shop::pricing", "shop::shipping"): [1]}
        self.assertEqual(self.edges(changed), {**self.edges(first), **added})
        self.assertEqual(self.edges(here), self.edges(first))
        self.assertEqual((first["worktree"], changed["worktree"], here["worktree"]), (other, other, self.root))
        self.assertEqual(here["snapshot"], first["snapshot"])
        self.assertNotEqual(changed["snapshot"], first["snapshot"])
        self.assertEqual(self.query("graph", "--repo", other)["refresh"], NOTHING)

    def test_a_new_tool_version_analyses_again(self):
        tool = os.path.join(self.home, "analyzer")
        self.fake(tool, "old")
        self.save_tool(tool)
        self.assertEqual(self.query("graph")["analysis"]["version"], "old")
        self.fake(tool, "new")
        answer = self.query("graph")
        self.assertEqual((answer["analysis"]["version"], answer["refresh"]["refreshed"]), ("new", True))

    def fake(self, path, version):
        """A tool whose index is empty: SCIP's encoding of no documents is no bytes."""
        with open(path, "w", encoding="utf-8") as f:
            f.write(f'#!/bin/sh\n[ "$1" = --version ] && echo {version} && exit\n: > "$4"\n')
        os.chmod(path, 0o755)

    def test_a_repository_without_rust_needs_no_tool(self):
        for name in ("src", "vendor"):
            shutil.rmtree(os.path.join(self.root, name))
        self.save_tool("no-such-analyzer")
        answer = self.query("graph")
        self.assertEqual((answer["status"], answer["notFound"]), ("not found", "no Rust modules"))


class RuntimeTest(RustRepo):
    """The graph of Jig's own runtime leads to its source."""

    @staticmethod
    def make_repo(target, tool="rust-analyzer"):
        target.tmp = tempfile.TemporaryDirectory()
        base = os.path.realpath(target.tmp.name)
        target.home, target.root = os.path.join(base, "home"), os.path.join(base, "repo")
        os.makedirs(target.home)
        shutil.copytree(os.path.join(CORE, "src"), os.path.join(target.root, "src"))
        for name in ("Cargo.toml", "Cargo.lock"):
            shutil.copy(os.path.join(CORE, name), target.root)
        RustRepo.save_tool(target, tool)
        run("git", "init", "-q", target.root)

    def test_a_jig_modules_locations_open_at_its_declaration_and_uses(self):
        answer = self.query("graph", "jig::repo")
        repo = next(m for m in answer["modules"] if m["id"] == "jig::repo")
        self.assertIn("mod repo;", GraphRepo.line(self, answer["worktree"], repo["declared"]))
        incoming = [d for d in answer["dependencies"] if d["to"] == "jig::repo" and d["from"] == "jig::status"]
        self.assertEqual(len(incoming), 1)
        self.assertIn("repo", GraphRepo.line(self, answer["worktree"], incoming[0]["sites"][0]))


if __name__ == "__main__":
    unittest.main()
