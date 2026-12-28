"""Tests for how a rust-modules proof is judged and shown: compare.mjs and render.mjs over real plans and proofs."""
import json
import re
import shutil
import unittest

from test_diagram import needs_node, node
from test_rust_modules import ADD_STOCK, PlannedRepo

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


if __name__ == "__main__":
    unittest.main()
