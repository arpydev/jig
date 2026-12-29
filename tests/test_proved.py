"""Tests for the proof a ticket run saves when it leaves verify: the pull request and the retro are refused when there
is none, or when code changed since.
"""
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fake_tracker  # noqa: E402
import jig_binary  # noqa: E402
from test_transition_advance import Moving  # noqa: E402
from ticket_project import judged  # noqa: E402

setUpModule = jig_binary.setUpModule
CREATE = "gh pr create --head 7-run --title t --body-file b.md"


class Proving(Moving):
    """A run at verify on its own branch, one commit of code ahead of main, with a fake `gh`."""

    def setUp(self):
        super().setUp()
        self.tracker = os.path.join(self.root, "tracker.json")
        programs = os.path.join(self.root, "programs")
        os.makedirs(programs)
        fake_tracker.install(programs)
        self.env.update(FAKE_TRACKER=self.tracker, PATH=programs + os.pathsep + self.env["PATH"],
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        self.git("switch", "-q", "-c", "main")
        self.write("shared.py", "one\n\n\n\n\n\n\n\nnine\n")
        self.git("switch", "-q", "-c", "7-run")
        self.write("src/a.py", "a\n")
        self.at("verify", owner={"host": "claude", "branch": "7-run", "worktree": None})

    def git(self, *args):
        r = subprocess.run(["git", *args], cwd=self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def write(self, path, text):
        os.makedirs(os.path.dirname(os.path.join(self.root, path)), exist_ok=True)
        with open(os.path.join(self.root, path), "w") as f:
            f.write(text)
        self.git("add", path)
        self.git("commit", "-q", "-m", path)

    def retro(self, *extra):
        return self.advance("7", "retro", "--approved", *extra)

    def prove(self):
        """Verify passes: the run asks to leave, which saves the proof before there is a pull request."""
        r = self.retro()
        self.assertEqual((r.returncode, "no open pull request" in r.stderr), (1, True), r.stderr)

    def open_pr(self, **fields):
        fake_tracker.save(self.tracker, {**fake_tracker.EMPTY, "prs": [{"head": "7-run", "body": "", **fields}]})

    def creating(self, command=CREATE, session="s1"):
        """Why the guard refuses to open the pull request, or None."""
        decision, reason = judged("stage-guard", session, command, cwd=self.root, env=self.env)
        return reason if decision == "deny" else None

    def refused_for(self, *names):
        """Both the pull request and the retro are refused, each naming the files."""
        reason = self.creating()
        self.open_pr()
        r = self.retro()
        self.assertEqual(r.returncode, 1, r.stdout)
        for said in (reason, r.stderr):
            self.assertIn(f"code changed since verify: {', '.join(names)}.", said or "")
        self.assertEqual(self.state()["phase"], "verify")

    def passes(self):
        self.assertIsNone(self.creating())
        self.open_pr()
        self.moves("7", "retro", "--approved")


class Proved(Proving):
    def test_leaving_verify_records_the_commit_it_proved(self):
        self.prove()
        self.assertEqual(self.state()["proof"], {"commit": self.git("rev-parse", "7-run"),
                                                 "base": self.git("rev-parse", "main")})
        self.assertEqual(self.state()["phase"], "verify")

    def test_the_pull_request_opens_only_after_verify_from_any_session(self):
        self.at("review")
        for session in ("s1", "another"):
            self.assertIn("verify hasn't been passed", self.creating(session=session) or "")
        self.at("verify")
        self.assertIsNotNone(self.creating("gh pr new"), "the folder's branch names the run")
        self.prove()
        for command in (CREATE, "gh pr create --fill", "gh pr new -H me:7-run"):
            for session in ("s1", "another"):
                self.assertIsNone(self.creating(command, session), command)
        self.assertIsNone(self.creating("gh pr create --head somebody-elses"))

    def test_a_head_flag_inside_quoted_text_is_not_the_branch(self):
        self.at("review")
        for command in ('gh pr create --title "Add -H flag support" --body b',
                        "gh pr create --title t --body 'pass --head other to it'"):
            self.assertIn("verify hasn't been passed", self.creating(command) or "", command)

    def test_changed_code_and_skill_text_are_named(self):
        self.prove()
        self.write("skills/x/SKILL.md", "do\n")
        self.write("src/a.py", "b\n")
        self.refused_for("skills/x/SKILL.md", "src/a.py")

    def test_docs_and_a_readme_pass(self):
        self.prove()
        self.write("docs/guide.md", "words\n")
        self.write("src/README.md", "words\n")
        self.passes()

    def test_code_moved_into_docs_is_still_a_change(self):
        self.prove()
        os.makedirs(os.path.join(self.root, "docs"))
        self.git("mv", "src/a.py", "docs/a.py")
        self.git("commit", "-q", "-m", "moved")
        self.refused_for("src/a.py")

    def test_only_the_root_docs_folder_passes(self):
        self.prove()
        self.write("src/docs/b.py", "b\n")
        self.refused_for("src/docs/b.py")

    def rebase_on_new_main(self, path, text):
        self.git("switch", "-q", "main")
        self.write(path, text)
        self.git("switch", "-q", "7-run")
        self.git("rebase", "-q", "main")

    def test_a_rebase_over_other_files_passes(self):
        self.prove()
        self.rebase_on_new_main("other.py", "theirs\n")
        self.passes()

    def test_a_rebase_over_a_file_the_ticket_changes_does_not(self):
        self.write("shared.py", "mine\n\n\n\n\n\n\n\nnine\n")
        self.prove()
        self.rebase_on_new_main("shared.py", "one\n\n\n\n\n\n\n\ntheirs\n")
        self.refused_for("shared.py")

    def test_a_commit_after_the_merge_is_a_change(self):
        self.prove()
        self.open_pr(state="MERGED")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "merge", "7-run")
        self.git("switch", "-q", "7-run")
        self.write("src/late.py", "late\n")
        self.assertIn("code changed since verify: src/late.py.", self.retro().stderr)

    def test_a_deleted_branch_is_judged_by_the_pull_requests_last_commit(self):
        self.prove()
        proved = self.git("rev-parse", "7-run")
        self.write("src/a.py", "b\n")
        changed = self.git("rev-parse", "7-run")
        self.git("switch", "-q", "main")
        self.git("branch", "-q", "-D", "7-run")
        self.open_pr(state="MERGED", oid=changed)
        self.assertIn("code changed since verify: src/a.py.", self.retro().stderr)
        self.open_pr(state="MERGED", oid=proved)
        self.moves("7", "retro", "--approved")

    def test_a_run_that_skips_verify_has_no_proof(self):
        self.at("review")
        self.ready("retro")
        self.open_pr()
        r = self.retro()
        self.assertIn("verify hasn't been passed", r.stderr)

    def test_asking_again_keeps_the_old_proof_until_verify_runs_again(self):
        self.prove()
        self.write("src/a.py", "b\n")
        self.open_pr()
        for extra in ((), ("--no-pr", "a test")):
            self.assertIn("code changed since verify: src/a.py.", self.retro(*extra).stderr)
        self.moves("7", "verify")
        self.assertNotIn("proof", self.state())
        self.moves("7", "retro", "--approved")

    def test_uncommitted_work_is_not_proved(self):
        self.at("verify", owner={"host": "claude", "branch": "7-run", "worktree": os.path.realpath(self.root)})
        with open(os.path.join(self.root, ".git", "info", "exclude"), "a") as f:
            f.write("*\n")
        with open(os.path.join(self.root, "src/a.py"), "w") as f:
            f.write("fixed at verify\n")
        self.open_pr()
        self.assertIn("uncommitted changes", self.retro().stderr)
        self.assertNotIn("proof", self.state())
        self.git("commit", "-q", "-a", "-m", "fix")
        self.moves("7", "retro", "--approved")

    def test_a_commit_that_reached_main_after_the_proof_is_a_change(self):
        self.prove()
        self.write("src/late.py", "late\n")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "merge", "7-run")
        self.git("switch", "-q", "7-run")
        self.open_pr(state="MERGED")
        self.assertIn("code changed since verify: src/late.py.", self.retro().stderr)

    def test_review_cannot_be_left_before_triage_passes(self):
        self.at("review")
        self.ready("deploy")
        with open(os.path.join(self.runs, "7-review.md"), "w") as f:
            f.write("## Spec\n\n### Findings\nS1 [none] untriaged\n## Correctness\n\n### Findings\nNo findings\n")
        self.assertIn("triage not done", self.advance("7", "deploy", "--approved").stderr)

    def test_a_skipped_verify_is_refused_before_anyone_is_asked(self):
        self.at("review")
        self.ready("retro")
        self.open_pr()
        r = self.advance("7", "retro", "--no-pr", "a test")
        self.assertEqual((r.returncode, "verify hasn't been passed" in r.stderr), (1, True), r.stderr)

    def test_a_proof_git_cannot_read_says_how_to_prove_again(self):
        self.at("verify", proof={"commit": "0" * 40, "base": "0" * 40})
        self.assertIn("Prove it again", self.creating() or "")

    def reopen(self, phase):
        """Reopen at <phase> with a saved review: whether it stands, and whether another review was promised."""
        review = os.path.join(self.runs, "7-review.md")
        os.makedirs(self.runs, exist_ok=True)
        with open(review, "w") as f:
            f.write("## Spec\n\n### Findings\nNo findings\n## Correctness\n\n### Findings\nNo findings\n")
        self.ready(phase)
        said = self.moves("7", phase, "--reopen", session="s2")
        return os.path.exists(review), "review and retro included" in said

    def test_reopening_after_review_keeps_the_saved_review(self):
        self.prove()
        self.open_pr()
        self.moves("7", "retro", "--approved")
        self.assertEqual(self.reopen("verify"), (True, False))
        self.moves("7", "retro", "--approved", session="s3")

    def test_reopening_at_review_sets_the_saved_review_aside(self):
        self.at("verify")
        self.assertEqual(self.reopen("review"), (False, True))


class Heads(Proving):
    """Which branch the guard takes a `gh pr create` to be for."""

    def setUp(self):
        super().setUp()
        self.at("review")

    def not_proved_yet(self, *commands):
        for command in commands:
            self.assertIn("verify hasn't been passed", self.creating(command) or "", command)

    def test_a_head_the_guard_cannot_read_means_the_folders_branch(self):
        self.not_proved_yet('gh pr create --head "$(git branch --show-current)" --title t', 'gh pr create --head "$B"',
                            "gh pr create --head $B", "gh pr create --head `git branch`")

    def test_every_spelling_of_the_head_flag_is_read(self):
        self.git("switch", "-q", "main")
        self.not_proved_yet("gh pr create --head 7-run", "gh pr create --head=7-run", "gh pr create -H7-run",
                            "gh pr create -H=7-run", "gh pr create -dH 7-run")

    def test_an_owner_or_bracket_around_the_branch_does_not_hide_it(self):
        self.git("switch", "-q", "main")
        self.not_proved_yet('gh pr create --head "$OWNER:7-run"', 'gh pr create --head "$(gh api user):7-run"',
                            '(gh pr create --title t -dH 7-run)', 'gh pr create -dH me:"7-run" --title t',
                            "gh pr create -dH other --head 7-run", "gh pr create --title -dH --head 7-run")

    def test_a_default_in_braces_means_the_folders_branch(self):
        self.not_proved_yet('gh pr create --head "${B:-x}"')

    def test_other_text_in_the_command_does_not_hide_the_head(self):
        self.git("switch", "-q", "main")
        self.not_proved_yet("# don't forget\ngh pr create --title 'x' --head 7-run",
                            "cat <<< hi\ngh pr create --head 7-run", "echo $((1<<2))\ngh pr create --head 7-run",
                            "gh pr create --head 7-run # --head other", "(gh pr create --head 7-run --title t)",
                            "gh pr create --head 7-run --title '-H' --body b")

    def test_only_the_pull_requests_own_flags_name_its_head(self):
        self.not_proved_yet('gh pr create --body "-H is a flag"')
        self.git("switch", "-q", "main")
        self.assertIsNone(self.creating('gh pr create --head other; curl -H "X: y" example.com'))

    def test_a_finished_run_does_not_hold_its_branch(self):
        self.at("review", finished="2026-12-01")
        self.assertIsNone(self.creating())


if __name__ == "__main__":
    unittest.main()
