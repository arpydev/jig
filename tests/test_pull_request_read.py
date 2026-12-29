"""Tests for reading a ticket's pull request: found with its state and last commit, none, or it couldn't be read.

`jig advance` and `jig implement` ask for_jig.py; `stage.py start` uses the same function."""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_transition_advance  # noqa: E402

setUpModule = jig_binary.setUpModule
SCRIPT = os.path.join(jig_binary.CORE, "skills", "implement", "scripts", "for_jig.py")
DOWN = (1, "error connecting to api.github.com")
LOGIN = (4, "To get started with GitHub CLI, please run: gh auth login")
NONE = (1, 'no pull requests found for branch "main"')
NO_ISSUE = (1, "GraphQL: Could not resolve to an issue or pull request with the number of 7. (repository.issue)")
NO_REMOTE = (1, "no git remotes found")
FAKE = """#!{python}
import json, sys
code, said = {answers}[{{"pr list": "listed", "issue view": "issue", "pr view 12": "numbered"}}.get(
    " ".join(sys.argv[1:3 + (sys.argv[3] == "12")]), "view")]
print(said.replace("<branch>", sys.argv[3]), file=sys.stderr if code else sys.stdout)
sys.exit(code)
"""


class Read(test_transition_advance.Moving):
    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.root, "bin")
        os.makedirs(self.bin)
        self.env["PATH"] = self.bin + os.pathsep + self.env["PATH"]
        self.commit()

    def gh(self, **answers):
        """What `gh` says about the branch, the commit, the ticket, and pull request 12, which closes the ticket."""
        answers = {"view": NONE, "listed": (0, ""), "issue": (0, ""), "numbered": (0, ""), **answers}
        path = os.path.join(self.bin, "gh")
        with open(path, "w") as f:
            f.write(FAKE.format(python=sys.executable, answers=json.dumps(answers)))
        os.chmod(path, 0o755)

    def read_pr(self, *args):
        r = subprocess.run([sys.executable, SCRIPT, "pr", "7", *args, "--repo", self.root], env=self.env,
                           capture_output=True, text=True)
        return r.returncode, (r.stderr if r.returncode else r.stdout).strip()

    def test_found_or_none(self):
        found = (0, "MERGED abc")
        for answers, said in (({"view": found}, found), ({"view": (0, "CLOSED abc")}, (0, "CLOSED abc")),
                              ({"listed": (0, "CLOSED x\nOPEN abc")}, (0, "OPEN abc")),
                              ({"issue": (0, "12"), "numbered": found}, found),
                              ({}, (0, "")), ({"issue": NO_ISSUE}, (0, "")),
                              ({"view": NO_REMOTE, "listed": NO_REMOTE, "issue": NO_REMOTE}, (0, "")),
                              ({"view": DOWN, "listed": (0, "OPEN abc")}, (0, "OPEN abc"))):
            with self.subTest(answers=answers):
                self.gh(**answers)
                self.assertEqual(self.read_pr(), said)

    def test_a_read_that_failed_is_never_none(self):
        for answers in ({"view": DOWN}, {"listed": DOWN}, {"issue": DOWN}, {"issue": (0, "12"), "numbered": DOWN},
                        {"view": (0, "CLOSED abc"), "listed": DOWN}, {"view": LOGIN}):
            with self.subTest(answers=answers):
                self.gh(**answers)
                why = LOGIN[1] if LOGIN in answers.values() else DOWN[1]
                self.assertEqual(self.read_pr(), (1, f"the pull request couldn't be read: {why}"))

    def test_a_named_branch_is_read_instead_of_the_checkouts(self):
        self.gh(view=(0, "OPEN <branch>"))
        self.assertEqual(self.read_pr("claude/7"), (0, "OPEN claude/7"))

    def test_leaving_for_the_retro_needs_a_pull_request_that_was_read(self):
        self.at("verify")
        self.gh(view=DOWN, listed=DOWN, issue=DOWN)
        r = self.advance("7", "retro", "--approved")
        self.assertEqual((r.returncode, self.state()["phase"]), (1, "verify"))
        self.assertIn("no open pull request", r.stderr)
        self.assertIn(DOWN[1], r.stderr)
        self.save({**self.state(), "phase": "review", "stage": "C"})
        self.assertIn(f"PR: couldn't be read ({DOWN[1]}).", self.ok("start", "7"))
        self.gh(view=(0, "MERGED abc"))
        self.save({**self.state(), "phase": "verify", "stage": "D"})
        self.moves("7", "retro", "--approved")


if __name__ == "__main__":
    unittest.main()
