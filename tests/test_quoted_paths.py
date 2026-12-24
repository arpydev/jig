"""Tests for how the guards read a git command whose `-C`, `-c` or `--option=` value is quoted or escaped, such as a
path with a space, or whose `push` is quoted, and how they read a `cd` before it: they answer as they do for a plain
command, and read the folder git would use."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

import test_hooks
from test_hooks import bash

CHECKS = os.path.join(test_hooks.CORE, "skills", "setup-workflow", "scripts", "checks.py")
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "stage-over", "commands.json")) as f:
    CARRIES_ON = json.load(f)


def spellings(path):
    """The ways a shell command can name the path."""
    return [f"'{path}'", f'"{path}"', path.replace(" ", "\\ "), path.replace(" ", "' '"), path.replace(" ", '" "')]


QUOTED_PUSHES = ('"push"', "'push'", "pu'sh'", "p\\ush")


class Outbound(unittest.TestCase):
    H = "outbound-guard.py"

    def setUp(self):
        test_hooks.isolate_pack_denylist(self)

    def test_a_push_asks_however_its_path_is_written(self):
        for path in spellings("/my work/7"):
            for command in (f"git -C {path} push", f"git -C {path} push -u origin claude/7", f"cd /x && git -C {path} push",
                            f"git -C /x -C {path} push", f"git --git-dir={path} push", f"X=1 git -C {path} push"):
                self.assertEqual(bash(self.H, command), "ask", command)
        for value in ("'user.name=A B'", '"user.name=A \\"B\\" C"', "user.name='A B'", "user.name=A\\ B"):
            self.assertEqual(bash(self.H, f"git -c {value} push"), "ask", value)

    def test_other_commands_there_still_pass(self):
        for path in spellings("/my work/7"):
            for command in (f"git -C {path} status", f"git -C {path} log push", f"git -C {path} commit -m 'then push'"):
                self.assertIsNone(bash(self.H, command), command)

    def test_a_quote_left_open_still_asks(self):
        for command in ("git -C '/x push", 'git -c "a push', "git -C it's push"):
            self.assertEqual(bash(self.H, command), "ask", command)

    def test_a_quoted_push_asks(self):
        for push in QUOTED_PUSHES:
            for command in (f"git {push}", f"git {push} -u origin claude/7", f"git -C /x {push}", f"git -C '/my x' {push}",
                            f"cd /x && git {push}"):
                self.assertEqual(bash(self.H, command), "ask", command)
        for command in ("git 'status'", 'git "log" push', "git 'commit' -m 'then push'", "git stash 'push'"):
            self.assertIsNone(bash(self.H, command), command)

    def test_every_push_and_pull_request_an_ended_session_may_send_asks(self):
        sent = [command for command in CARRIES_ON["allowed"] if command.startswith(("git", "gh"))]
        self.assertGreater(len(sent), 10)
        for command in sent:
            self.assertEqual(bash(self.H, command), "ask", command)


class Git(unittest.TestCase):
    """git-guard's rules in a repository, and a worktree of it, whose path has a space and the word push."""
    H = "git-guard.py"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(os.path.realpath(self.tmp.name), "my push", "repo")
        self.worktree = os.path.join(os.path.dirname(self.repo), "tree")
        os.makedirs(os.path.join(self.repo, ".claude"))
        self.git("init", "-q", "-b", "main")
        with open(os.path.join(self.repo, ".claude", "workflow.json"), "w") as f:
            json.dump({"checks": "true"}, f)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        self.git("worktree", "add", "-q", "-b", "claude/wt", self.worktree)

    def git(self, *args):
        subprocess.run(["git", "-C", self.repo, "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                       capture_output=True)

    def assert_answers(self, expected, folder, command):
        for path in spellings(folder):
            for given in (f"-C {path}", f"-C {path} -c 'user.name=A B'", f"--no-pager -C / -C {path}"):
                with self.subTest(given=given, command=command):
                    self.assertEqual(bash(self.H, f"git {given} {command}"), expected)

    def test_every_rule_holds_however_the_path_is_written(self):
        self.assert_answers("deny", "/my work/7", "push --force")
        self.assert_answers("ask", "/my work/7", "merge origin/main")
        self.assert_answers("ask", "/my work/7", "pull")
        self.assert_answers(None, "/my work/7", "pull --rebase")
        self.assert_answers(None, "/my work/7", "push --force-with-lease")

    def test_a_branch_is_judged_in_the_folder_named(self):
        for command in ("switch -c claude/x", "checkout -b claude/x", "switch claude/wt"):
            self.assert_answers("ask", self.repo, command)
        self.assert_answers(None, self.repo, "switch main")
        self.assert_answers(None, self.worktree, "switch -c claude/x")

    def test_a_push_needs_the_checks_of_the_folder_named(self):
        self.assert_answers("deny", self.repo, "push origin main")
        subprocess.run([sys.executable, CHECKS, self.repo], check=True, capture_output=True)
        self.assert_answers(None, self.repo, "push origin main")

    def test_a_push_needs_the_checks_of_the_folder_cd_names(self):
        def answers(expected):
            for path in spellings(self.repo):
                for command in (f"cd {path} && git push origin main", f"cd / && cd {path}; git push origin main"):
                    self.assertEqual(bash(self.H, command), expected, command)
        answers("deny")
        self.assertEqual(bash(self.H, "cd 'my push/repo' && git push", cwd=self.tmp.name), "deny", "a relative path")
        subprocess.run([sys.executable, CHECKS, self.repo], check=True, capture_output=True)
        answers(None)

    def test_a_branch_is_judged_in_the_folder_cd_names(self):
        for path, expected in ((self.repo, "ask"), (self.worktree, None)):
            for spelling in spellings(path):
                command = f"cd {spelling} && git switch -c claude/x"
                self.assertEqual(bash(self.H, command), expected, command)

    def test_a_quoted_push_is_held_to_the_rules(self):
        for push in QUOTED_PUSHES:
            self.assertEqual(bash(self.H, f"git {push} --force"), "deny", push)
            self.assertEqual(bash(self.H, f"git {push} origin main", cwd=self.repo), "deny", push)
            self.assertEqual(bash(self.H, f"git -C '{self.repo}' {push} origin main"), "deny", push)
            self.assertIsNone(bash(self.H, f"git {push} --force-with-lease"), push)

    def test_only_a_merge_asks_about_main(self):
        for command in ("git merge-base HEAD main", "git merge-base --is-ancestor x origin/main", "git -C /x merge-base main x",
                        "git merge-tree main x"):
            self.assertIsNone(bash(self.H, command), command)
        for command in ("git merge main", "git merge --no-ff origin/main", "git merge-base main x && git merge main"):
            self.assertEqual(bash(self.H, command), "ask", command)

    def test_a_commit_and_push_in_one_call_is_told_to_split(self):
        command = f"git -C '{self.repo}' commit -qam b && git -C '{self.repo}' push"
        self.assertIn("commit in one call, then push in the next",
                      test_hooks.reason(self.H, "Bash", {"command": command})["permissionDecisionReason"])

    def test_the_strictest_answer_wins(self):
        for command in ("git -C '/x pull' push --force", "git -C '/x push --force' pull", "git -C '/x push -f' status"):
            self.assertEqual(bash(self.H, command), "deny", command)


class PublicPush(unittest.TestCase):
    def test_the_folder_named_is_scanned_for_the_denylist(self):
        project = test_hooks.PublicPush()
        project.setUp()
        self.addCleanup(project.tearDown)
        folder = os.path.join(project.tmp.name, "my push", "repo")
        os.makedirs(os.path.dirname(folder))
        os.rename(project.repo, folder)
        project.repo = folder
        project.denylist("AcmeCorp\n")
        project.commit("notes.md", "AcmeCorp\n")
        for path in spellings(folder):
            for command in (f"git -C {path} push", f"git -C {path} push origin HEAD", f"git -c 'a.b=C D' -C {path} push",
                            f"git -C {path} 'push'", f"cd {path} && git 'push' origin HEAD"):
                with self.subTest(command):
                    out = test_hooks.reason(project.H, "Bash", {"command": command}, env=project.env)
                    self.assertEqual(out["permissionDecision"], "deny")
                    self.assertIn("notes.md", out["permissionDecisionReason"])


class Commit(unittest.TestCase):
    def test_a_commit_needs_a_run_in_the_folder_named(self):
        project = test_hooks.RunGuard()
        project.setUp()
        self.addCleanup(project.tearDown)
        folder = os.path.join(project.root, "my commit", "repo")
        os.makedirs(os.path.dirname(folder))
        os.rename(project.repo, folder)
        for path in spellings(folder):
            for command in (f"git -C {path} commit -m x", f"git -c 'user.name=A B' -C {path} commit -m x",
                            f"make && git -C {path} commit -m x"):
                with self.subTest(command):
                    self.assertEqual(project.decision("Bash", {"command": command}, cwd=project.plain), "deny")
            for command in (f"cd {path} && git commit -m x", f"cd {path}&&git commit -m x", f"make; cd {path} && git commit"):
                with self.subTest(command):
                    self.assertEqual(project.decision("Bash", {"command": command}, cwd=project.plain), "deny")
            leaving = f"cd {path.replace('repo', 'elsewhere')} && git commit -m x"
            self.assertIsNone(project.decision("Bash", {"command": leaving}, cwd=folder), leaving)
        plain = os.path.join(project.root, "repo")
        os.symlink(folder, plain)
        for command in (f"git -C '{plain} commit -m x", f"git -C '{plain} -C '{plain} commit -m x",
                        f"cd '{plain} && git commit -m x"):
            self.assertEqual(project.decision("Bash", {"command": command}, cwd=project.plain), "deny", "a quote left open")
        for path in spellings(folder):
            self.assertIsNone(project.decision("Bash", {"command": f"git -C {path} log commit"}, cwd=project.plain))
        elsewhere = f"git -C '{os.path.dirname(folder)}' commit -m x"
        self.assertIsNone(project.decision("Bash", {"command": elsewhere}, cwd=folder), "it commits in the other folder")


if __name__ == "__main__":
    unittest.main()
