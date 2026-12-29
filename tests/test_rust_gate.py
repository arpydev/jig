"""Tests for how `jig` blocks on a rust-modules proof that is unverified or out of date."""
import json
import os
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_transition_advance  # noqa: E402
import test_transition_merge  # noqa: E402
from test_drive import git  # noqa: E402
from test_rust_modules import PATTERNS  # noqa: E402

setUpModule = jig_binary.setUpModule
GAP = "src/lost.rs is loaded by no module"
NOTHING = {"kind": "rust-modules", "title": "t", "crates": ["shop"], "nodes": [], "edges": []}


def record(runs, graphs, commit, **proof):
    """A plan of no module changes, and a proof of `commit` that found none."""
    os.makedirs(runs, exist_ok=True)
    proved = {**NOTHING, "commit": commit, "patterns": PATTERNS, **proof}
    for name, graph in (("plan", NOTHING), ("proof", proved)):
        with open(os.path.join(runs, f"{graphs}-{name}.json"), "w", encoding="utf-8") as f:
            json.dump(graph, f)


class SingleTicketTest(test_transition_advance.Moving):
    def setUp(self):
        if not shutil.which("node"):
            self.skipTest("node is not installed: the diagram scripts need Node")
        super().setUp()
        self.at("build")
        self.ready("verify")

    def add(self, rel):
        path = os.path.join(self.root, rel)
        with open(path, "w") as f:
            f.write("\n")
        subprocess.run(["git", "-C", self.root, "add", rel], check=True)
        return self.commit()

    def refused(self, said):
        r = self.advance("7", "verify", "--approved")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(said, r.stderr)

    def test_an_unverified_proof_blocks_until_the_developer_passes_it_with_a_logged_reason(self):
        record(self.runs, "7", self.commit(), unverified=GAP)
        self.refused(f"the proof diagram is unverified: {GAP}")
        self.moves("7", "verify", "--approved", "--skip-diagram", "a generated file")
        self.assertIn("a generated file", self.read(self.log))

    def test_a_stale_proof_blocks_an_advance_run_from_a_subfolder(self):
        record(self.runs, "7", self.commit())
        self.add("late.rs")
        folder = os.path.join(self.root, "docs")
        os.makedirs(folder, exist_ok=True)
        command = jig_binary.as_session(["advance", "7", "verify", "--approved"], "s1")
        r = subprocess.run(command, cwd=folder, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("out of date", r.stderr)

    def test_a_rust_change_after_the_proof_asks_for_a_new_one_and_another_file_does_not(self):
        proved = self.commit()
        record(self.runs, "7", proved)
        self.add("late.rs")
        self.refused(f"the proof diagram is out of date: late.rs changed since {proved[:7]}")
        record(self.runs, "7", self.head())
        self.add("notes.md")
        self.moves("7", "verify", "--approved")


class SpecRunTest(test_transition_merge.Merging):
    def setUp(self):
        if not shutil.which("node"):
            self.skipTest("node is not installed: the diagram scripts need Node")
        super().setUp()
        self.passing()

    def proved(self, **proof):
        commit = git("rev-parse", "HEAD", cwd=self.path())
        record(self.runs, "s1-1", commit, **proof)
        return commit

    def refused(self, said):
        for command in (("merge", "s1", "1", "--approved"), ("checks", "s1", "1")):
            r = self.run_it("jig", *command)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn(said, r.stderr)
        self.not_merged("pass")

    def test_an_unverified_proof_blocks(self):
        self.proved(unverified=GAP)
        self.refused(f"the proof diagram is unverified: {GAP}")

    def test_a_rust_change_after_the_proof_blocks_and_another_file_does_not(self):
        proved = self.proved()
        self.write("late.rs", "\n", base=self.path(), commit=True)
        self.refused(f"the proof diagram is out of date: late.rs changed since {proved[:7]}")
        self.proved()
        self.write("notes.md", "\n", base=self.path(), commit=True)
        self.says("jig", "merge", "s1", "1", "--approved")


if __name__ == "__main__":
    unittest.main()
