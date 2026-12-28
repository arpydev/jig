"""Tests for how a rust-modules proof is judged and shown: compare.mjs and render.mjs over real plans and proofs."""
import json
import os
import re
import shutil
import unittest

from test_code_index import FIXTURES as CODE_FIXTURES
from test_diagram import needs_node, node
from test_drive import SETTINGS, RunRepo, git, setUpModule  # noqa: F401
from test_rust_modules import ADD_STOCK, STOCK, PlannedRepo

DROP_TAG = {"dependencies": {"remove": [["shop::orders", "tag"]]}}


class ProofRepo(PlannedRepo):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        needs_node()

    def built(self, changes, build=lambda: None):
        self.planned(changes)
        build()
        self.git("add", "-A")
        self.git("commit", "-qm", "build", "--allow-empty")
        self.prove()

    def drop_tag(self):
        self.edit("src/orders.rs", "use tag::tag;\n", "")
        self.edit("src/orders.rs", "tag(&item.name)", "item.name.clone()")

    def change(self, name, **values):
        record = dict(self.read(name), **values)
        with open(self.path(name), "w", encoding="utf-8") as f:
            json.dump(record, f)


class CompareTest(ProofRepo):
    def said(self):
        r = node("compare.mjs", self.path("plan"), self.path("proof"))
        self.assertIn(r.returncode, (0, 1), r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(r.returncode, 1 if lines else 0)
        return sorted(lines)

    def test_the_planned_changes_match_and_a_test_only_module_is_left_out(self):
        def build():
            self.add_stock()
            self.drop_tag()
            self.edit("src/lib.rs", "pub mod orders;\n", "#[cfg(test)]\nmod checks;\npub mod orders;\n")
            self.write("src/checks.rs", "use crate::pricing::VAT;\n")

        self.built({**ADD_STOCK, "dependencies": {**ADD_STOCK["dependencies"], **DROP_TAG["dependencies"]}}, build)
        self.assertEqual(self.said(), [])

    def test_changes_that_did_not_happen_are_missing(self):
        self.built({**ADD_STOCK, "dependencies": {**ADD_STOCK["dependencies"], **DROP_TAG["dependencies"]}})
        self.assertEqual(self.said(), ["missing added dependency shop::stock -> shop::pricing",
                                       "missing added module shop::stock",
                                       "missing removed dependency shop::orders -> tag"])

    def test_changes_nobody_planned_are_extra(self):
        def build():
            self.add_stock()
            self.drop_tag()

        self.built({}, build)
        self.assertEqual(self.said(), ["extra added dependency shop::stock -> shop::pricing",
                                       "extra added module shop::stock",
                                       "extra removed dependency shop::orders -> tag"])

    def test_an_unverified_proof_never_matches(self):
        self.built({})
        self.change("proof", unverified="the analysis settings differ from the plan's; plan again")
        self.assertEqual(self.said(), ["unverified: the analysis settings differ from the plan's; plan again"])

    def test_a_crate_the_plan_names_and_the_proof_did_not_check_fails(self):
        self.built(ADD_STOCK, self.add_stock)
        self.change("plan", crates=["shop", "tag"])
        self.assertEqual(self.said(), ["missing crate tag: the proof didn't check it"])


class PageTest(ProofRepo):
    def page(self):
        out = self.path("proof").replace(".json", ".html")
        r = node("render.mjs", self.path("proof"), out, self.path("plan"))
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(out, encoding="utf-8") as f:
            return f.read()

    def followed(self, html, change):
        """The source lines each link in the list item for `change` opens, by the link's label."""
        item = re.search(rf"<li[^>]*>(?:(?!</li>).)*?{re.escape(change)}(?:(?!</li>).)*</li>", html, re.S)
        self.assertTrue(item, change)
        opened = {}
        for target, label in re.findall(r'<a href="#([^"]+)">([^<]+)</a>', item.group(0)):
            section = re.search(rf'<section id="{target}" tabindex="-1".*?</section>', html, re.S)
            self.assertTrue(section, target)
            back = re.search(r'<a href="#([^"]+)">Back', section.group(0)).group(1)
            self.assertIn(f'id="{back}"', item.group(0))
            opened[label] = section.group(0)
        return opened

    def test_unexpected_and_removed_dependencies_link_to_their_lines_without_the_worktree(self):
        def build():
            self.add_stock()
            self.drop_tag()

        self.built(DROP_TAG, build)
        base, head = self.read("before")["commit"][:7], self.read("proof")["commit"][:7]
        shutil.rmtree(self.root)
        html = self.page()

        added = self.followed(html, "unexpected added dependency shop::stock -&gt; shop::pricing")
        label = f"added dependency shop::stock -&gt; shop::pricing: src/stock.rs line 1 at {head}"
        self.assertEqual(list(added), [label, label.replace("line 1", "line 4")])
        self.assertIn("<mark>&gt; 1  use crate::pricing::VAT;</mark>", added[label])
        removed = self.followed(html, "removed dependency shop::orders -&gt; tag")
        label = f"removed dependency shop::orders -&gt; tag: src/orders.rs line 8 at {base}"
        self.assertIn(label, removed)
        self.assertIn("use tag::tag;", removed[label])
        self.assertNotIn("unexpected removed", html)
        self.assertNotIn("<script", html)

    def test_a_change_that_did_not_happen_is_marked_and_crates_not_checked_are_named(self):
        self.built(ADD_STOCK)
        html = self.page()
        self.followed(html, "missing added module shop::stock")
        self.followed(html, "missing added dependency shop::stock -&gt; shop::pricing")
        for drawn in ('<g class="node" data-id="shop::stock" data-mark="mismatch"',
                      '<g class="edge" data-from="shop::stock" data-to="shop::pricing" data-mark="mismatch"',
                      "Crates not checked: shop[src/main.rs], tag.", '<svg role="img" aria-label="'):
            self.assertIn(drawn, html)

    def test_an_unverified_proof_says_why(self):
        self.built({})
        self.change("proof", unverified="extraction failed: no <tool>", nodes=[], edges=[])
        self.assertIn("Unverified: extraction failed: no &lt;tool&gt;", self.page())


class DriveTest(RunRepo):
    """`drive.py diagram` for the rust-modules kind, in the ticket's worktree or a single ticket's checkout."""

    def setUp(self):
        needs_node()
        if not shutil.which("rust-analyzer"):
            self.skipTest("rust-analyzer is not on PATH")
        super().setUp()
        real = os.path.expanduser("~")
        self.env.update(HOME=os.path.join(self.tmp.name, "home"),
                        CARGO_HOME=os.environ.get("CARGO_HOME", os.path.join(real, ".cargo")),
                        RUSTUP_HOME=os.environ.get("RUSTUP_HOME", os.path.join(real, ".rustup")))
        shutil.copytree(os.path.join(CODE_FIXTURES, "rust-shop"), self.root, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("target"))
        self.write(".claude/workflow.json", json.dumps(dict(SETTINGS, ast={"rust": "rust-analyzer"})))
        self.write(".gitignore", ".claude/workflow-runs/\nsetup-ran\ntarget/\n")
        git("add", "-A", "--", "src", "vendor", "Cargo.toml", "Cargo.lock", ".gitignore", ".claude/workflow.json",
            cwd=self.root)
        git("commit", "-qm", "shop", cwd=self.root)

    def build(self, checkout):
        self.write("src/stock.rs", STOCK, base=checkout)
        with open(os.path.join(checkout, "src", "lib.rs")) as f:
            lib = f.read().replace("mod pricing;\n", "mod pricing;\npub mod stock;\n")
        self.write("src/lib.rs", lib, base=checkout)
        git("add", "-A", "--", "src", cwd=checkout)
        git("commit", "-qm", "stock", cwd=checkout)

    def planned(self, run, changes, *args):
        listed = self.write("changes.json", json.dumps(changes))
        return self.ok("diagram", run, "plan", listed, "--kind", "rust-modules", *args)

    def proof(self, run, *args):
        return self.drive("diagram", run, "proof", "--kind", "rust-modules", *args)

    def record(self, name):
        with open(os.path.join(self.runs, name)) as f:
            return json.load(f)

    def spec_ticket(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        self.jig_ok("claim", "s1", "1")
        return self.state()["tickets"]["1"]["worktree"]

    def test_a_spec_ticket_plans_and_proves_in_its_worktree_from_the_integration_branch(self):
        wt = self.spec_ticket()
        out = self.planned("s1", ADD_STOCK, "--ticket", "1")
        self.assertIn("Show the developer: ", out)
        self.assertEqual(self.record("s1-1-plan.json")["base"], "claude/s1")
        self.build(wt)
        r = self.proof("s1", "--ticket", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("#1: proof matches plan (rust-modules)", r.stdout)
        self.assertEqual(self.record("s1-1-proof.json")["commit"], git("rev-parse", "HEAD", cwd=wt))

    def test_a_proof_takes_the_base_it_is_given(self):
        wt = self.spec_ticket()
        self.planned("s1", ADD_STOCK, "--ticket", "1")
        self.build(wt)
        saved = dict(self.record("s1-1-plan.json"), base="claude/gone")
        with open(os.path.join(self.runs, "s1-1-plan.json"), "w") as f:
            json.dump(saved, f)
        r = self.proof("s1", "--ticket", "1", "--base", "claude/s1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_plan_made_again_judges_the_proof_already_there(self):
        wt = self.spec_ticket()
        self.planned("s1", ADD_STOCK, "--ticket", "1")
        self.build(wt)
        self.proof("s1", "--ticket", "1")
        self.assertIn("doesn't match this plan", self.planned("s1", {}, "--ticket", "1"))

    def test_a_spec_level_diagram_is_read_from_the_integration_worktree(self):
        self.ok("start", "s1", "--tickets", self.tickets, "--base", "main")
        wt = self.state()["worktree"]
        self.planned("s1", ADD_STOCK)
        self.assertEqual(self.record("s1-plan.json")["base"], "main")
        self.build(wt)
        r = self.proof("s1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.record("s1-proof.json")["commit"], git("rev-parse", "HEAD", cwd=wt))

    def test_an_unplanned_change_is_shown_and_stops_the_merge_at_level_2_until_it_is_planned(self):
        self.write(".claude/workflow-runs/grades.md", "**Current autonomy level: 2.**\n")
        wt = self.spec_ticket()
        self.planned("s1", {}, "--ticket", "1")
        self.build(wt)
        r = self.proof("s1", "--ticket", "1")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("extra added module shop::stock", r.stdout)
        with open(os.path.join(self.runs, "s1-1-proof.html")) as f:
            self.assertIn("unexpected added module shop::stock", f.read())
        self.assertFalse(os.path.exists(os.path.join(self.runs, "s1-1-pr.md")))
        r = self.jig("checks", "s1", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("proof diagram doesn't match the plan diagram", r.stderr + r.stdout)
        out = self.planned("s1", ADD_STOCK, "--ticket", "1")
        self.assertIn("The existing proof diagram matches this plan.", out)
        self.assertTrue(os.path.exists(os.path.join(self.runs, "s1-1-pr.md")))

    def test_a_single_ticket_plans_and_proves_in_its_own_checkout(self):
        git("switch", "-qc", "work", cwd=self.root)
        self.planned("9", ADD_STOCK, "--base", "main")
        self.build(self.root)
        r = self.proof("9")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("9: proof matches plan (rust-modules)", r.stdout)

    def test_a_script_refusal_reaches_the_developer(self):
        git("switch", "-qc", "work", cwd=self.root)
        listed = self.write("changes.json", json.dumps({"modules": {"remove": ["shop::nope"]}}))
        r = self.drive("diagram", "9", "plan", listed, "--kind", "rust-modules", "--base", "main")
        self.assertEqual(r.returncode, 2)
        self.assertIn("there is no module shop::nope", r.stderr)


if __name__ == "__main__":
    unittest.main()
