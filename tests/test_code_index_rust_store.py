"""Tests for the code index's stored Rust results: when code_index.py keeps, refreshes and deletes them."""
import json
import os
import shutil
import unittest

from test_code_index import CORE
from test_code_index_rust import NOTHING, RUST_FILES, RustRepo


class StoreTest(RustRepo):
    """A store that can't be read, or that other scripts wrote, is extracted again."""

    def test_a_corrupt_store_is_rebuilt(self):
        self.query("definition", "main")
        folder = os.path.join(self.home, ".claude", "code-index")
        for name in os.listdir(folder):
            with open(os.path.join(folder, name), "w") as f:
                f.write('{"files": ')
        self.assertEqual(self.query("definition", "main")["refresh"]["reparsed"], RUST_FILES)

    def test_an_index_from_before_the_extractor_was_recorded_is_extracted_again_once(self):
        self.query("callers", "price_of")
        folder = os.path.join(self.home, ".claude", "code-index")
        store, = (os.path.join(folder, name) for name in os.listdir(folder) if name.endswith(".rust.json"))
        with open(store) as f:
            index = json.load(f)
        index.pop("extractor", None)
        for entry in index["files"]["src/orders.rs"]["entries"]:
            entry["from"] = "src/main.rs"
        with open(store, "w") as f:
            json.dump(index, f)
        answer = self.query("callers", "price_of")
        self.assertEqual(self.rows(answer, "file", "from")[0], ("src/orders.rs", "src/pricing.rs"))
        self.assertEqual(answer["refresh"]["reparsed"], RUST_FILES)
        self.assertEqual(self.query("callers", "price_of")["refresh"], NOTHING)

    def test_a_changed_extractor_refreshes_the_index_once(self):
        self.query("definition", "main")
        for folder in ("skills/ast", "skills/setup-workflow", "hooks"):
            shutil.copytree(os.path.join(CORE, folder), os.path.join(self.home, folder))
        scripts = os.path.join(self.home, "skills", "ast", "scripts")
        code_index = os.path.join(scripts, "code_index.py")
        self.assertEqual(self.query("definition", "main", script=code_index)["refresh"], NOTHING)
        with open(os.path.join(scripts, "rust_graph.py"), "a") as f:
            f.write("CHANGED = True\n")
        self.assertEqual(self.query("definition", "main", script=code_index)["refresh"]["reparsed"], RUST_FILES)
        self.assertEqual(self.query("definition", "main", script=code_index)["refresh"], NOTHING)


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
