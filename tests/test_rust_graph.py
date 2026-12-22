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


class OneCrateRepo(RustRepo):
    """A repository holding one small crate, written from FILES."""

    shared = True
    FILES = {}

    @classmethod
    def make_repo(cls, target, tool="rust-analyzer"):
        target.tmp = tempfile.TemporaryDirectory()
        base = os.path.realpath(target.tmp.name)
        target.home, target.root = os.path.join(base, "home"), os.path.join(base, "repo")
        os.makedirs(target.home)
        for name, text in {"Cargo.toml": '[package]\nname = "a"\nversion = "0.1.0"\nedition = "2021"\n', **cls.FILES}.items():
            os.makedirs(os.path.dirname(os.path.join(target.root, name)), exist_ok=True)
            RustRepo.write(target, name, text)
        RustRepo.save_tool(target, tool)
        run("git", "init", "-q", target.root)

    def sites(self, answer):
        return {(d["from"], d["to"]): [(s["file"], s["line"]) for s in d["sites"]] for d in answer["dependencies"]}

    def modules(self, answer):
        return [(m["id"], m["file"], m["line"], m["cfg"]) for m in answer["modules"]]


class AlternativeModulesTest(OneCrateRepo):
    """Modules of one name under different conditions stay apart, each at its own file."""

    FILES = {
        "src/lib.rs": "mod helper;\nmod other;\n"
                      "#[cfg(not(unix))]\nmod imp { pub fn go() { crate::other::two(); } }\n"
                      "#[cfg(unix)]\nmod imp { pub fn go() { crate::helper::one(); } }\n"
                      '#[cfg(windows)]\n#[path = "os/w.rs"]\npub(crate) mod sys;\n'
                      '#[cfg(unix)]\n#[path = "os/u.rs"]\npub(crate) mod sys;\n'
                      "pub fn run() { imp::go(); sys::go(); }\n"
                      "mod same;\n",
        "src/helper.rs": "pub fn one() {}\n",
        "src/other.rs": "pub fn two() {}\n",
        "src/os/u.rs": "pub fn go() { crate::helper::one(); }\n",
        "src/os/w.rs": "use crate::other;\npub fn go() { other::two(); }\n",
        "src/same.rs": '#[cfg(unix)]\nmod deep;\n#[cfg(windows)]\n#[path = "deep_w.rs"]\nmod deep;\n'
                       "#[test]\nmod y { use crate::helper::one; }\n#[test]\nmod y { use crate::other::two; }\n",
        "src/same/deep.rs": "use crate::helper::one;\n",
        "src/deep_w.rs": "use crate::other::two;\n",
    }

    def test_each_has_its_own_id_and_file(self):
        self.assertEqual(self.modules(self.query("graph")), [
            ("a", "src/lib.rs", 1, None),
            ("a::helper", "src/helper.rs", 1, None),
            ("a::imp[not(unix)]", "src/lib.rs", 4, "not(unix)"),
            ("a::imp[unix]", "src/lib.rs", 6, "unix"),
            ("a::other", "src/other.rs", 1, None),
            ("a::same", "src/same.rs", 1, None),
            ("a::same::deep[unix]", "src/same/deep.rs", 1, "unix"),
            ("a::same::deep[windows]", "src/deep_w.rs", 1, "windows"),
            ("a::same::y[src/same.rs:7]", "src/same.rs", 7, None),
            ("a::same::y[src/same.rs:9]", "src/same.rs", 9, None),
            ("a::sys[unix]", "src/os/u.rs", 1, "unix"),
            ("a::sys[windows]", "src/os/w.rs", 1, "windows")])

    def test_each_keeps_its_own_dependencies(self):
        sites = self.sites(self.query("graph"))
        self.assertEqual(sites["a::imp[unix]", "a::helper"], [("src/lib.rs", 6)])
        self.assertEqual(sites["a::imp[not(unix)]", "a::other"], [("src/lib.rs", 4)])
        self.assertNotIn(("a::imp[unix]", "a::other"), sites)
        self.assertEqual(sites["a::sys[unix]", "a::helper"], [("src/os/u.rs", 1)])

    def test_a_use_of_the_name_leads_to_the_one_that_is_built(self):
        sites = self.sites(self.query("graph"))
        self.assertEqual({pair for pair in sites if pair[0] == "a"}, {("a", "a::imp[unix]"), ("a", "a::sys[unix]")})

    def test_a_file_the_tool_did_not_read_is_reached_with_its_names_unresolved(self):
        answer = self.query("graph")
        self.assertEqual(answer["unreached"], [])
        self.assertEqual([(u["name"], u["file"], u["line"]) for u in answer["unresolved"] if u["module"] == "a::sys[windows]"],
                         [("crate::other", "src/os/w.rs", 1), ("other::two", "src/os/w.rs", 2)])
        self.assertIs(answer["analysis"]["complete"], False)


class ModuleFileTest(OneCrateRepo):
    """Each alternative is found where Rust would look for it."""

    FILES = {
        "src/lib.rs": "mod helper;\n"
                      'mod outer {\n#[cfg(unix)]\n#[path = "leaf_u.rs"]\nmod leaf;\n#[cfg(windows)]\nmod leaf;\n}\n'
                      '#[path = "os/u.rs"]\nmod sys;\n'
                      '#[cfg_attr(unix, path = "attr_u.rs")]\nmod attr;\n'
                      '#[cfg(windows)]\n#[cfg_attr(windows, path = "pair_w.rs")]\nmod pair;\n'
                      '#[cfg(unix)]\n#[cfg_attr(unix, path = "pair_u.rs")]\nmod pair;\n'
                      '#[path = "moved"]\nmod outside { mod inside; }\n'
                      "#[cfg(unix)]\nmod both;\n#[cfg(windows)]\nmod both;\n",
        "src/helper.rs": "pub fn one() {}\n",
        "src/outer/leaf_u.rs": "",
        "src/outer/leaf.rs": "",
        "src/os/u.rs": '#[cfg(unix)]\n#[path = "part_u.rs"]\nmod part;\n#[cfg(windows)]\nmod part;\n',
        "src/os/part_u.rs": "",
        "src/os/part.rs": "",
        "src/attr.rs": "",
        "src/attr_u.rs": "",
        "src/pair_u.rs": "",
        "src/pair_w.rs": "",
        "src/moved/inside.rs": "",
        "src/both.rs": "use crate::helper::one;\n",
    }

    def test_the_file_follows_the_module_it_is_declared_in(self):
        files = {m["id"]: m["file"] for m in self.query("graph")["modules"]}
        self.assertEqual((files["a::outer::leaf[unix]"], files["a::outer::leaf[windows]"]), ("src/outer/leaf_u.rs", "src/outer/leaf.rs"))
        self.assertEqual((files["a::sys::part[unix]"], files["a::sys::part[windows]"]), ("src/os/part_u.rs", "src/os/part.rs"))

    def test_a_conditional_path_is_the_file_the_tool_read(self):
        answer = self.query("graph")
        files = {m["id"]: m["file"] for m in answer["modules"]}
        self.assertEqual(files["a::attr"], "src/attr_u.rs")
        self.assertEqual((files["a::pair[unix]"], files["a::pair[windows]"]), ("src/pair_u.rs", "src/pair_w.rs"))
        self.assertEqual(answer["unreached"], ["src/attr.rs"])

    def test_a_file_found_by_a_rule_the_index_does_not_know_is_the_one_the_tool_read(self):
        files = {m["id"]: m["file"] for m in self.query("graph")["modules"]}
        self.assertEqual(files["a::outside::inside"], "src/moved/inside.rs")

    def test_alternatives_that_share_a_file_each_have_its_dependencies(self):
        self.assertEqual(self.sites(self.query("graph")), {
            (f"a::both[{name}]", "a::helper"): [("src/both.rs", 1)] for name in ("unix", "windows")})


class UncheckedNamesTest(OneCrateRepo):
    """The answer says which kinds of name it never lists, even when it lists nothing."""

    FILES = {"src/lib.rs": "#[derive(Missing)]\npub struct S;\npub fn f(s: S) -> u32 { gone!(); s.missing; missing }\n"}

    def test_names_it_does_not_check_are_named_beside_complete(self):
        answer = self.query("graph")
        self.assertEqual((answer["unresolved"], answer["analysis"]["complete"]), ([], True))
        kinds = ["lowercase names used alone", "fields", "macro calls", "names in attributes", "standard prelude names"]
        self.assertEqual(answer["analysis"]["notChecked"], kinds)
        self.save_tool("no-such-analyzer")
        self.assertEqual(json.loads(self.index("graph").stdout)["analysis"]["notChecked"], kinds)


class UnknownNamesTest(OneCrateRepo):
    """A name that does not exist is listed though nothing imports it."""

    FILES = {"src/lib.rs": "pub struct S<T>(T);\n"
                           "pub fn f<K: Copy>(x: Nope, k: K) -> Missing<K> {\n"
                           "    Ghost { a: 1 };\n"
                           "    Phantom(2);\n"
                           "    let y: Vec<Unknown> = Vec::new();\n"
                           "    LIMIT\n"
                           "}\n"
                           "macro_rules! make { ($Kind:ident) => { struct Made; fn made<Q>(q: Q) -> Option<$Kind> { Some(Lost) } } }\n"
                           "pub fn g<B: Into<Bound>>(_: B) {}\n"}

    def test_types_literals_and_constructors_are_listed(self):
        answer = self.query("graph")
        self.assertEqual([(u["name"], u["line"]) for u in answer["unresolved"]], [
            ("Missing", 2), ("Nope", 2), ("Ghost", 3), ("Phantom", 4), ("Unknown", 5), ("LIMIT", 6), ("Lost", 8), ("Bound", 9)])
        self.assertIs(answer["analysis"]["complete"], False)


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
