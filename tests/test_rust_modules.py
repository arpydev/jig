"""Tests for the rust-modules diagram kind's plan and proof, over the shop crate in a throwaway repository."""
import json
import os
import sys
import unittest

from test_code_index import CORE
from test_code_index_rust import RustRepo
from test_status_flow import run

SCRIPTS = os.path.join(CORE, "skills", "diagram", "kinds", "rust-modules", "scripts")
SCRIPT = os.path.join(SCRIPTS, "rust_modules.py")
sys.path.insert(0, SCRIPTS)
from rust_modules import PATTERNS  # noqa: E402, F401
STOCK = "use crate::pricing::VAT;\n\npub fn rate() -> u32 {\n    VAT\n}\n"
ADD_STOCK = {"modules": {"add": ["shop::stock"]}, "dependencies": {"add": [["shop::stock", "shop::pricing"]]}}


class PlannedRepo(RustRepo):
    """The shop crate committed on `main`, with work carried on a branch and run files kept outside the checkout."""

    def setUp(self):
        super().setUp()
        self.runs = os.path.join(os.path.dirname(self.root), "runs")
        os.makedirs(self.runs)
        self.git("add", "-A")
        self.commit("base")
        self.git("branch", "-M", "main")
        self.git("switch", "-qc", "work")

    def git(self, *args):
        r = run("git", "-C", self.root, "-c", "user.name=t", "-c", "user.email=t@t", *args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def commit(self, message="change"):
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def add_stock(self):
        self.write("src/stock.rs", STOCK)
        self.edit("src/lib.rs", "mod pricing;\n", "mod pricing;\npub mod stock;\n")

    def path(self, name):
        return os.path.join(self.runs, f"7-{name}.json")

    def read(self, name):
        with open(self.path(name), encoding="utf-8") as f:
            return json.load(f)

    def plan(self, changes, *args):
        listed = os.path.join(self.runs, "changes.json")
        with open(listed, "w", encoding="utf-8") as f:
            json.dump(changes, f)
        return self.index("plan", listed, self.path("plan"), "--base", "main", *args, script=SCRIPT)

    def planned(self, changes):
        r = self.plan(changes)
        self.assertEqual(r.returncode, 0, r.stderr)

    def prove(self):
        r = self.index("proof", self.path("plan"), self.path("proof"), script=SCRIPT)
        self.assertEqual(r.returncode, 0, r.stderr)
        return self.read("proof")

    def marks(self, graph):
        nodes = {n["id"]: n["mark"] for n in graph["nodes"] if n["mark"] != "unchanged"}
        edges = {(e["from"], e["to"]): e["mark"] for e in graph["edges"]}
        return nodes, edges


class SavedRecordTest(PlannedRepo):
    def test_the_plan_and_the_proof_save_what_they_read_and_what_changed(self):
        base = self.git("rev-parse", "main")
        self.planned(ADD_STOCK)
        self.add_stock()
        head = self.commit()
        proof = self.prove()

        plan, before, after = self.read("plan"), self.read("before"), self.read("after")
        for record, commit in ((plan, base), (before, base), (proof, head), (after, head)):
            self.assertEqual(record["commit"], commit)
            self.assertTrue(record["snapshot"])
            self.assertEqual(record["analysis"]["settings"]["cfg"], {"setTest": True})
        self.assertNotEqual(plan["snapshot"], proof["snapshot"])
        self.assertEqual(plan["changes"]["dependencies"]["add"], [["shop::stock", "shop::pricing"]])
        self.assertEqual(plan["crates"], ["shop"])
        self.assertEqual(proof["crates"], ["shop"])
        self.assertIn("tag", proof["unchecked"])
        self.assertNotIn("shop::stock", [m["id"] for m in before["graph"]["modules"]])
        self.assertIn("shop::stock", [m["id"] for m in after["graph"]["modules"]])
        added = ({"shop::stock": "added"}, {("shop::stock", "shop::pricing"): "added"})
        self.assertEqual(self.marks(plan), added)
        self.assertEqual(self.marks(proof), added)
        source = proof["edges"][0]["sources"][0]
        self.assertEqual((source["file"], source["line"], source["commit"]), ("src/stock.rs", 1, head))
        self.assertIn([1, "use crate::pricing::VAT;"], source["lines"])
        self.assertNotIn("unverified", proof)

    def test_uncommitted_rust_files_are_refused(self):
        self.add_stock()
        r = self.plan(ADD_STOCK)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("src/stock.rs", r.stderr)
        self.assertFalse(os.path.exists(self.path("plan")))


class ChangedTest(PlannedRepo):
    def test_a_list_that_does_not_fit_the_code_is_refused(self):
        r = self.plan({"modules": {"add": ["shop::pricing"], "remove": ["shop::gone"]},
                       "dependencies": {"remove": [["shop::pricing", "shop::orders"]]}})
        self.assertNotEqual(r.returncode, 0)
        for said in ("module shop::pricing already exists", "there is no module shop::gone",
                     "there is no dependency shop::pricing -> shop::orders"):
            self.assertIn(said, r.stderr)
        self.assertFalse(os.path.exists(self.path("plan")))

    def test_what_was_not_planned_and_what_did_not_happen_both_show(self):
        self.planned({"modules": {"add": ["shop::stock"]}, "dependencies": {"remove": [["shop::orders", "tag"]]}})
        self.write("src/extra.rs", "#[cfg(test)]\nmod checks {\n    use crate::pricing::VAT;\n}\n"
                                   "pub fn one() -> usize {\n    crate::orders::place_order(&[]).len()\n}\n")
        self.edit("src/lib.rs", "mod pricing;\n", "mod pricing;\npub mod extra;\n")
        self.commit()
        self.assertEqual(self.marks(self.prove()),
                         ({"shop::extra": "added"},
                          {("shop::extra", "shop::orders"): "added", ("shop::orders", "tag"): "unchanged"}))

    def test_no_module_changes_checks_every_crate(self):
        self.planned({})
        self.add_stock()
        self.commit()
        proof = self.prove()
        self.assertEqual(proof["unchecked"], [])
        self.assertEqual(self.marks(proof)[0], {"shop::stock": "added"})


class UnverifiedTest(PlannedRepo):
    def reason(self):
        proof = self.prove()
        self.assertEqual((proof["nodes"], proof["edges"]), ([], []))
        return proof["unverified"]

    def test_a_file_no_module_loads_is_unverified_only_inside_the_source_folder(self):
        self.planned(ADD_STOCK)
        self.add_stock()
        os.makedirs(os.path.join(self.root, "kept"))
        self.write("kept/loose.rs", "fn loose() {}\n")
        self.commit()
        self.assertNotIn("unverified", self.prove())
        self.write("src/loose.rs", "fn loose() {}\n")
        self.commit()
        self.assertIn("src/loose.rs", self.reason())

    def test_a_name_that_leads_nowhere_is_unverified(self):
        self.planned(ADD_STOCK)
        self.add_stock()
        self.edit("src/stock.rs", "VAT\n}", "VAT + crate::gone::rate()\n}")
        self.commit()
        self.assertIn("leads nowhere", self.reason())

    def test_other_settings_than_the_plans_are_unverified(self):
        self.planned(ADD_STOCK)
        saved = self.read("before")
        saved["analysis"]["version"] = "rust-analyzer 0.1"
        with open(self.path("before"), "w", encoding="utf-8") as f:
            json.dump(saved, f)
        self.add_stock()
        self.commit()
        self.assertIn("settings differ", self.reason())

    def test_a_missing_tool_is_unverified(self):
        self.planned(ADD_STOCK)
        self.add_stock()
        self.save_tool("no-such-analyzer")
        self.commit()
        self.assertIn("no-such-analyzer", self.reason())


class MovedBaseTest(PlannedRepo):
    def test_a_newer_base_brings_its_own_changes_into_the_before_graph(self):
        self.planned(ADD_STOCK)
        self.add_stock()
        self.commit()
        self.git("switch", "-q", "main")
        self.edit("src/pricing.rs", "use std::fmt;\n", "use std::fmt;\nuse tag::tag as _tag;\n")
        moved = self.commit()
        self.git("switch", "-q", "work")
        self.git("rebase", "-q", "main")
        self.assertEqual(self.marks(self.prove()),
                         ({"shop::stock": "added"}, {("shop::stock", "shop::pricing"): "added"}))
        self.assertEqual(self.read("before")["commit"], moved)

    def test_a_plan_made_again_mid_build_still_counts_the_builds_changes(self):
        self.planned(ADD_STOCK)
        self.add_stock()
        self.commit()
        self.planned(ADD_STOCK)
        self.assertEqual(self.read("before")["commit"], self.git("rev-parse", "main"))
        self.assertEqual(self.marks(self.prove())[1], {("shop::stock", "shop::pricing"): "added"})


if __name__ == "__main__":
    unittest.main()
