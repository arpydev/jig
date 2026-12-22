"""Tests for the core's hooks (hooks/) and scripts/hooks.py, which installs their entries."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS = os.path.join(CORE, "hooks")
HOOKS_PY = os.path.join(CORE, "scripts", "hooks.py")


def reason(hook, tool, tool_input, cwd="/tmp", env=None):
    payload = json.dumps({"tool_name": tool, "tool_input": tool_input, "cwd": cwd, "session_id": "t"})
    out = subprocess.run([sys.executable, "-I", os.path.join(HOOKS, hook)], input=payload,
                         capture_output=True, text=True, check=True, env=env).stdout.strip()
    return json.loads(out)["hookSpecificOutput"] if out else None


def run(hook, tool, tool_input, cwd="/tmp", env=None):
    out = reason(hook, tool, tool_input, cwd, env)
    return out["permissionDecision"] if out else None


def bash(hook, command, cwd="/tmp"):
    return run(hook, "Bash", {"command": command}, cwd)


def isolate_pack_denylist(test):
    home = tempfile.TemporaryDirectory()
    test.addCleanup(home.cleanup)
    patch = mock.patch.dict(os.environ, CLAUDE_HOME=home.name)
    patch.start()
    test.addCleanup(patch.stop)


class Outbound(unittest.TestCase):
    H = "outbound-guard.py"

    def setUp(self):
        isolate_pack_denylist(self)

    def test_jira_writes_ask(self):
        for tool in ("createJiraIssue", "editJiraIssue", "addOrEditJiraIssueComment", "transitionJiraIssue", "executeWrite"):
            self.assertEqual(run(self.H, f"mcp__plugin_atlassian_atlassian__{tool}", {"body": "hi"}), "ask", tool)

    def test_jira_reads_pass(self):
        self.assertIsNone(run(self.H, "mcp__plugin_atlassian_atlassian__getJiraIssue", {"issueIdOrKey": "X-1"}))

    def test_bash_writes_ask(self):
        for cmd in ("git push origin x", "git -C /x push", "cd x && git push --force-with-lease",
                    "gh pr create --fill", "gh pr comment 1 -b hi", "gh pr review 1 --approve",
                    "gh issue create -t x", "gh api repos/a/b/issues -f body=x", "gh api -X POST repos/a/b"):
            self.assertEqual(bash(self.H, cmd), "ask", cmd)

    def test_bash_reads_pass(self):
        for cmd in ("git status", "git log --oneline", "git commit -m 'push the button'", "gh pr view 1",
                    "gh pr list", "gh api repos/a/b/pulls", "echo push"):
            self.assertIsNone(bash(self.H, cmd), cmd)

    def test_pack_checks_deny(self):
        with tempfile.TemporaryDirectory() as checks:
            with open(os.path.join(checks, "secret-word.py"), "w") as f:
                f.write("def check(text):\n    return 'no secrets' if 'sesame' in text else None\n")
            env = dict(os.environ, OUTBOUND_CHECKS_DIR=checks)
            self.assertEqual(run(self.H, "Bash", {"command": "gh pr comment 1 -b sesame"}, env=env), "deny")
            self.assertEqual(run(self.H, "Bash", {"command": "gh pr comment 1 -b hello"}, env=env), "ask")

    def test_pack_writes_ask_and_get_checked(self):
        with tempfile.TemporaryDirectory() as checks:
            with open(os.path.join(checks, "tracker.py"), "w") as f:
                f.write("WRITES = [(r'(^|/)tracker\\s+post\\b', 'tracker post')]\n"
                        "def check(text):\n    return 'no secrets' if 'sesame' in text else None\n")
            env = dict(os.environ, OUTBOUND_CHECKS_DIR=checks)
            self.assertEqual(run(self.H, "Bash", {"command": "python3 bin/tracker post 1 <<'EOF'\nhi\nEOF"}, env=env), "ask")
            self.assertEqual(run(self.H, "Bash", {"command": "tracker post 1 <<'EOF'\nsesame\nEOF"}, env=env), "deny")
            self.assertIsNone(run(self.H, "Bash", {"command": "tracker show 1"}, env=env))

    def test_a_broken_check_still_asks(self):
        with tempfile.TemporaryDirectory() as checks:
            with open(os.path.join(checks, "broken.py"), "w") as f:
                f.write("def check(text, cwd):\n    raise TimeoutError\n")
            env = dict(os.environ, OUTBOUND_CHECKS_DIR=checks)
            self.assertEqual(run(self.H, "Bash", {"command": "git push"}, env=env), "ask")

    def test_a_broken_warning_still_asks(self):
        with tempfile.TemporaryDirectory() as checks:
            with open(os.path.join(checks, "broken.py"), "w") as f:
                f.write("def warn(text, cwd):\n    raise TimeoutError\n")
            env = dict(os.environ, OUTBOUND_CHECKS_DIR=checks)
            self.assertEqual(run(self.H, "Bash", {"command": "git push"}, env=env), "ask")

    def test_pack_checks_warn_without_blocking(self):
        with tempfile.TemporaryDirectory() as checks:
            with open(os.path.join(checks, "nudge.py"), "w") as f:
                f.write("def warn(text, cwd):\n    return ['Mind the gap.'] if 'gap' in text else []\n")
            env = dict(os.environ, OUTBOUND_CHECKS_DIR=checks)
            out = reason(self.H, "Bash", {"command": "gh pr comment 1 -b gap"}, env=env)
            self.assertEqual(out["permissionDecision"], "ask")
            self.assertIn("Mind the gap.", out["permissionDecisionReason"])

    def test_knowledge_check_warns_on_areas_not_yet_known(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "shop")
            subprocess.run(["git", "init", "-q", repo], check=True)
            os.makedirs(os.path.join(tmp, "knowledge"))
            with open(os.path.join(tmp, "knowledge", "shop.md"), "w") as f:
                f.write("# Knowledge map: shop\n\n## Baskets\n\n- Level: followed it\n- Paths: src/baskets/\n")
            env = dict(os.environ, KNOWLEDGE_DIR=os.path.join(tmp, "knowledge"))
            out = reason(self.H, "Bash", {"command": "gh pr comment 1 -b 'basket total fix'"}, cwd=repo, env=env)
            self.assertEqual(out["permissionDecision"], "ask")
            self.assertIn("Baskets (level is followed it)", out["permissionDecisionReason"])
            out = reason(self.H, "Bash", {"command": "gh pr comment 1 -b 'unrelated'"}, cwd=repo, env=env)
            self.assertNotIn("Knowledge map", out["permissionDecisionReason"])


class Brevity(unittest.TestCase):
    """The brevity check: a PR body stays short and carries no tool footer; fenced blocks don't count."""
    H = "outbound-guard.py"
    LONG = " ".join(["word"] * 160)

    def setUp(self):
        isolate_pack_denylist(self)

    def test_short_body_asks(self):
        self.assertEqual(bash(self.H, "gh pr create -t x --body 'Adds a thing.'"), "ask")

    def test_long_body_denied(self):
        self.assertEqual(bash(self.H, f"gh pr create -t x --body '{self.LONG}'"), "deny")
        self.assertEqual(bash(self.H, f"gh pr edit 3 -b '{self.LONG}'"), "deny")

    def test_footer_denied(self):
        self.assertEqual(bash(self.H, "gh pr create -t x --body 'Fix.\n\nGenerated with Claude Code'"), "deny")

    def test_heredoc_body_is_read(self):
        cmd = f"gh pr create -t x --body \"$(cat <<'EOF'\n{self.LONG}\nEOF\n)\""
        self.assertEqual(bash(self.H, cmd), "deny")

    def test_fenced_mermaid_does_not_count(self):
        diagram = "```mermaid\n" + "\n".join(f"A{i} --> B{i}" for i in range(80)) + "\n```"
        cmd = f"gh pr create -t x --body \"$(cat <<'EOF'\nAdds a thing.\n{diagram}\nEOF\n)\""
        self.assertEqual(bash(self.H, cmd), "ask")

    def test_body_file_relative_to_cwd(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "body.md"), "w") as f:
                f.write(self.LONG)
            self.assertEqual(bash(self.H, "gh pr create -t x --body-file body.md", cwd=tmp), "deny")

    def test_other_commands_untouched(self):
        self.assertEqual(bash(self.H, f"gh pr comment 1 -b '{self.LONG}'"), "ask")
        self.assertEqual(bash(self.H, "git checkout -b x && gh pr create --fill"), "ask")


class PublicPush(unittest.TestCase):
    """The public-push check: a push to a public repository is scanned against each pack's denylist."""
    H = "outbound-guard.py"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.home, self.pack, self.repo = (os.path.join(t, n) for n in ("home", "pack", "repo"))
        os.makedirs(self.home)
        os.makedirs(self.pack)
        with open(os.path.join(self.home, "workflow-packs"), "w") as f:
            f.write(self.pack + "\n")
        bin_dir = os.path.join(t, "bin")
        os.makedirs(bin_dir)
        self.gh = os.path.join(bin_dir, "gh")
        self.visibility("PUBLIC")
        self.env = dict(os.environ, CLAUDE_HOME=self.home, PATH=bin_dir + os.pathsep + os.environ["PATH"],
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        subprocess.run(["git", "init", "-q", "--bare", os.path.join(t, "remote.git")], check=True)
        subprocess.run(["git", "clone", "-q", os.path.join(t, "remote.git"), self.repo], check=True, capture_output=True)
        self.commit("README.md", "hello\n")
        self.git("push", "-q", "origin", "HEAD")

    def tearDown(self):
        self.tmp.cleanup()

    def visibility(self, value):
        with open(self.gh, "w") as f:
            f.write(f"#!/bin/sh\necho {value}\n")
        os.chmod(self.gh, 0o755)

    def git(self, *args):
        subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True, env=self.env)

    def commit(self, name, text):
        with open(os.path.join(self.repo, name), "w") as f:
            f.write(text)
        self.git("add", name)
        self.git("commit", "-q", "-m", name)

    def denylist(self, text):
        with open(os.path.join(self.pack, "outbound-denylist.txt"), "w") as f:
            f.write(text)

    def push(self):
        return reason(self.H, "Bash", {"command": "git push origin HEAD"}, cwd=self.repo, env=self.env)

    def test_denylisted_word_denies_and_names_the_file(self):
        self.denylist("# workplace names\nAcmeCorp\n")
        self.commit("notes.md", "Ran it for acmecorp today.\n")
        out = self.push()
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("notes.md", out["permissionDecisionReason"])
        self.assertNotIn("acmecorp", out["permissionDecisionReason"].lower())

    def test_denylisted_word_in_a_cd_then_push_command_denies(self):
        self.denylist("AcmeCorp\n")
        self.commit("notes.md", "AcmeCorp\n")
        out = reason(self.H, "Bash", {"command": f"cd {self.repo} && git push"}, cwd="/tmp", env=self.env)
        self.assertEqual(out["permissionDecision"], "deny")

    def test_clean_push_asks_as_before(self):
        self.denylist("AcmeCorp\n")
        self.commit("notes.md", "Nothing to see; acmecorpus is a different word.\n")
        out = self.push()
        self.assertEqual(out["permissionDecision"], "ask")

    def test_no_denylist_stays_silent(self):
        self.commit("notes.md", "AcmeCorp\n")
        self.assertEqual(self.push()["permissionDecision"], "ask")

    def test_private_repository_is_not_scanned(self):
        self.denylist("AcmeCorp\n")
        self.visibility("PRIVATE")
        self.commit("notes.md", "AcmeCorp\n")
        self.assertEqual(self.push()["permissionDecision"], "ask")

    def test_an_exact_case_line_lets_other_cases_through(self):
        self.denylist("=Bridge\n=ABC\n")
        self.commit("notes.md", "const db = bridge(url); let abc = 0; import 'bridge-redis'\n")
        self.assertEqual(self.push()["permissionDecision"], "ask")

    def test_an_exact_case_line_denies_its_own_case(self):
        self.denylist("=Bridge\n=ABC\n")
        self.commit("notes.md", "Built for Bridge\n")
        self.assertEqual(self.push()["permissionDecision"], "deny")

    def test_an_exact_case_line_denies_a_ticket_key(self):
        self.denylist("=Bridge\n=ABC\n")
        self.commit("notes.md", "Fixed ABC-123\n")
        self.assertEqual(self.push()["permissionDecision"], "deny")

    def test_word_joined_by_an_underscore_denies(self):
        self.denylist("AcmeCorp\n")
        self.commit("notes.md", "see acmecorp_api\n")
        self.assertEqual(self.push()["permissionDecision"], "deny")

    def test_a_word_in_a_file_path_is_masked_in_the_reason(self):
        self.denylist("AcmeCorp\n")
        self.commit("acmecorp-notes.md", "hello\n")
        out = self.push()
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("***-notes.md", out["permissionDecisionReason"])
        self.assertNotIn("acmecorp", out["permissionDecisionReason"].lower())

    def test_a_non_ascii_path_is_named(self):
        self.denylist("AcmeCorp\n")
        self.commit("café.md", "AcmeCorp\n")
        self.assertIn("café.md", self.push()["permissionDecisionReason"])

    def test_a_line_starting_with_plus_plus_does_not_hide_later_lines(self):
        self.denylist("AcmeCorp\n")
        self.commit("notes.md", "++ counter\nAcmeCorp\n")
        self.assertEqual(self.push()["permissionDecision"], "deny")

    def test_noprefix_config_does_not_hide_files(self):
        self.denylist("AcmeCorp\n")
        self.git("config", "diff.noprefix", "true")
        self.commit("notes.md", "AcmeCorp\n")
        self.assertEqual(self.push()["permissionDecision"], "deny")

    def test_pushing_another_branch_is_scanned(self):
        self.denylist("AcmeCorp\n")
        self.git("switch", "-q", "-c", "feat")
        self.commit("notes.md", "AcmeCorp\n")
        self.git("switch", "-q", "-")
        out = reason(self.H, "Bash", {"command": "git push origin feat"}, cwd=self.repo, env=self.env)
        self.assertEqual(out["permissionDecision"], "deny")

    def test_a_failing_gh_stays_silent(self):
        self.denylist("AcmeCorp\n")
        with open(self.gh, "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        self.commit("notes.md", "AcmeCorp\n")
        self.assertEqual(self.push()["permissionDecision"], "ask")

    def owners(self, text):
        with open(os.path.join(self.pack, "outbound-owners.txt"), "w") as f:
            f.write(text)

    def push_to(self, url):
        self.git("remote", "add", "gh", url)
        return reason(self.H, "Bash", {"command": "git push gh HEAD"}, cwd=self.repo, env=self.env)

    def gh_write(self, command):
        return reason(self.H, "Bash", {"command": command}, cwd=self.repo, env=self.env)["permissionDecision"]

    def test_private_repository_outside_the_workplace_owners_denies(self):
        self.denylist("AcmeCorp\n")
        self.owners("# workplace\nAcmeOrg\n")
        self.visibility("PRIVATE")
        self.commit("notes.md", "AcmeCorp\n")
        self.assertEqual(self.push_to("https://github.com/someone/tool.git")["permissionDecision"], "deny")

    def test_a_workplace_owner_repository_is_not_scanned(self):
        self.denylist("AcmeCorp\n")
        self.owners("AcmeOrg\n")
        self.commit("notes.md", "AcmeCorp\n")
        self.assertEqual(self.push_to("git@github.com:acmeorg/app.git")["permissionDecision"], "ask")

    def test_a_workplace_owner_on_bitbucket_is_not_scanned(self):
        self.denylist("AcmeCorp\n")
        self.owners("AcmeOrg\n")
        self.commit("notes.md", "AcmeCorp\n")
        self.assertEqual(self.push_to("git@bitbucket.org:acmeorg/app.git")["permissionDecision"], "ask")

    def test_an_unknown_owner_is_scanned_when_owners_are_listed(self):
        self.denylist("AcmeCorp\n")
        self.owners("AcmeOrg\n")
        self.visibility("PRIVATE")
        self.commit("notes.md", "AcmeCorp\n")
        self.assertEqual(self.push()["permissionDecision"], "deny")

    def test_a_denylisted_word_in_a_commit_message_denies(self):
        self.denylist("AcmeCorp\n")
        with open(os.path.join(self.repo, "notes.md"), "w") as f:
            f.write("clean\n")
        self.git("add", "notes.md")
        self.git("commit", "-q", "-m", "Fix the AcmeCorp bug")
        out = self.push()
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("commit message", out["permissionDecisionReason"])

    def test_a_denylisted_word_in_a_branch_name_denies(self):
        self.denylist("ACME\n")
        self.git("switch", "-q", "-c", "fix/acme-123")
        self.commit("notes.md", "clean\n")
        out = self.push()
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("fix/***-123", out["permissionDecisionReason"])

    def test_gh_issue_body_outside_the_workplace_denies(self):
        self.denylist("AcmeCorp\n")
        self.owners("AcmeOrg\n")
        self.assertEqual(self.gh_write("gh issue create -R someone/tool --title t --body 'about AcmeCorp'"), "deny")

    def test_gh_body_file_outside_the_workplace_denies(self):
        self.denylist("AcmeCorp\n")
        self.owners("AcmeOrg\n")
        with open(os.path.join(self.repo, "body.md"), "w") as f:
            f.write("about AcmeCorp\n")
        self.assertEqual(self.gh_write("gh pr create -R someone/tool --title t --body-file body.md"), "deny")

    def test_gh_api_path_names_the_repository(self):
        self.denylist("AcmeCorp\n")
        self.owners("AcmeOrg\n")
        self.assertEqual(self.gh_write("gh api repos/acmeorg/app/issues -f body=AcmeCorp"), "ask")
        self.assertEqual(self.gh_write("gh api repos/someone/tool/issues -f body=AcmeCorp"), "deny")

    def test_gh_write_to_a_workplace_repository_asks(self):
        self.denylist("AcmeCorp\n")
        self.owners("AcmeOrg\n")
        self.assertEqual(self.gh_write("gh pr comment 1 --repo AcmeOrg/app --body 'AcmeCorp'"), "ask")

    def test_gh_write_without_owners_checks_only_public_repositories(self):
        self.denylist("AcmeCorp\n")
        self.assertEqual(self.gh_write("gh issue comment 1 -R someone/tool --body AcmeCorp"), "deny")
        self.visibility("PRIVATE")
        self.assertEqual(self.gh_write("gh issue comment 1 -R someone/tool --body AcmeCorp"), "ask")


class Git(unittest.TestCase):
    H = "git-guard.py"

    def test_force_push_denied(self):
        for cmd in ("git push --force", "git push -f origin x", "git push origin +x", "cd a && git push -uf origin x"):
            self.assertEqual(bash(self.H, cmd), "deny", cmd)

    def test_lease_allowed(self):
        self.assertIsNone(bash(self.H, "git push --force-with-lease origin x"))
        self.assertIsNone(bash(self.H, "git push -u origin x"))
        self.assertIsNone(bash(self.H, "git push --follow-tags"))

    def test_update_branch_asks(self):
        self.assertEqual(bash(self.H, "gh pr update-branch 12"), "ask")

    def test_pack_rules_not_in_the_core(self):
        self.assertIsNone(bash(self.H, "gh pr merge 12 --squash"))
        self.assertIsNone(bash(self.H, "git push", cwd="/tmp/pack-repo"))

    def test_merge_main_asks(self):
        self.assertEqual(bash(self.H, "git merge origin/main"), "ask")
        self.assertEqual(bash(self.H, "git pull origin main"), "ask")
        self.assertIsNone(bash(self.H, "git merge --abort"))
        self.assertIsNone(bash(self.H, "git pull --rebase"))
        self.assertIsNone(bash(self.H, "git pull --ff-only"))
        self.assertIsNone(bash(self.H, "git rebase origin/main"))


class BranchInMainCheckout(unittest.TestCase):
    H = "git-guard.py"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.join(os.path.realpath(self.tmp.name), "repo")
        git = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
        subprocess.run([*git, "init", "-q", "-b", "main", self.repo], check=True)
        subprocess.run([*git, "-C", self.repo, "commit", "-q", "--allow-empty", "-m", "init"], check=True)
        self.worktree = os.path.join(os.path.realpath(self.tmp.name), "wt")
        subprocess.run([*git, "-C", self.repo, "worktree", "add", "-q", "-b", "claude/wt", self.worktree], check=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_new_branch_or_a_switch_in_a_main_checkout_asks(self):
        for cmd in ("git switch -c claude/x", "git checkout -b claude/x", "git switch claude/wt",
                    "git switch -C claude/x origin/main"):
            self.assertEqual(bash(self.H, cmd, cwd=self.repo), "ask", cmd)
        self.assertEqual(bash(self.H, f"git -C {self.repo} switch -c claude/x", cwd="/tmp"), "ask")
        self.assertEqual(bash(self.H, f"cd {self.repo} && git checkout -b claude/x", cwd="/tmp"), "ask")

    def test_a_linked_worktree_the_default_branch_and_other_folders_pass(self):
        self.assertIsNone(bash(self.H, "git switch -c claude/x", cwd=self.worktree))
        self.assertIsNone(bash(self.H, "git switch main", cwd=self.repo))
        self.assertIsNone(bash(self.H, "git checkout -- a.txt", cwd=self.repo))
        self.assertIsNone(bash(self.H, "git switch -c claude/x", cwd="/tmp"))
        self.assertIsNone(bash(self.H, f"git -C {self.repo} worktree add ../w -b claude/x --no-track origin/main",
                               cwd="/tmp"))


class PushNeedsPassingChecks(unittest.TestCase):
    H = "git-guard.py"
    CHECKS_PY = os.path.join(CORE, "skills", "setup-workflow", "scripts", "checks.py")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.realpath(self.tmp.name)
        self.git("init", "-q")
        self.settings("true")
        self.commit("a.txt", "one")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        subprocess.run(["git", "-C", self.repo, "-c", "user.email=t@t", "-c", "user.name=t", *args],
                       check=True, capture_output=True)

    def settings(self, checks, **more):
        os.makedirs(os.path.join(self.repo, ".claude"), exist_ok=True)
        with open(os.path.join(self.repo, ".claude", "workflow.json"), "w") as f:
            json.dump({"checks": checks, **more}, f)

    def commit(self, name, text):
        with open(os.path.join(self.repo, name), "w") as f:
            f.write(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", name)

    def run_checks(self):
        return self.checks_output().returncode

    def checks_output(self):
        return subprocess.run([sys.executable, self.CHECKS_PY, self.repo], capture_output=True, text=True)

    def failed_trees(self):
        path = os.path.join(self.repo, ".git", "workflow-checks-failed")
        return open(path).read().split() if os.path.exists(path) else []

    def push(self, cmd="git push origin main"):
        return bash(self.H, cmd, cwd=self.repo)

    def test_push_denied_until_the_checks_pass_on_head(self):
        self.assertEqual(self.push(), "deny")
        self.assertEqual(self.run_checks(), 0)
        self.assertIsNone(self.push())
        self.assertIsNone(self.push("git push --force-with-lease origin main"))
        self.assertIsNone(bash(self.H, f"git -C {self.repo} push", cwd="/tmp"))
        self.assertIsNone(bash(self.H, f"cd {self.repo} && git push", cwd="/tmp"))

    def test_checks_run_without_the_flag_that_hides_stale_bytecode(self):
        self.settings('test -z "$PYTHONDONTWRITEBYTECODE"')
        r = subprocess.run([sys.executable, self.CHECKS_PY, self.repo], capture_output=True, text=True,
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_new_commit_needs_the_checks_again(self):
        self.run_checks()
        self.commit("b.txt", "two")
        self.assertEqual(self.push(), "deny")

    def test_checks_run_before_committing_cover_the_commit(self):
        with open(os.path.join(self.repo, "b.txt"), "w") as f:
            f.write("two")
        self.run_checks()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "b")
        self.assertIsNone(self.push())

    def test_a_commit_and_push_in_one_call_is_told_to_split(self):
        with open(os.path.join(self.repo, "a.txt"), "w") as f:
            f.write("two")
        self.run_checks()
        out = reason(self.H, "Bash", {"command": "git commit -qam b && git push origin main"}, self.repo)
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("commit in one call, then push in the next", out["permissionDecisionReason"])
        self.assertNotIn("then push in the next", reason(self.H, "Bash", {"command": "git push origin main"},
                                                         self.repo)["permissionDecisionReason"])

    def test_untracked_files_left_out_of_the_commit_do_not_block_the_push(self):
        with open(os.path.join(self.repo, "notes.md"), "w") as f:
            f.write("local only")
        self.run_checks()
        self.assertIsNone(self.push())

    def test_an_uncommitted_change_to_a_tracked_file_still_blocks_the_push(self):
        with open(os.path.join(self.repo, "a.txt"), "w") as f:
            f.write("changed after commit")
        self.run_checks()
        self.assertEqual(self.push(), "deny")

    def on_a_branch_with_a_local_edit(self, local):
        self.git("checkout", "-q", "-b", "feature")
        self.commit("b.txt", "branch work")
        with open(os.path.join(self.repo, local), "w") as f:
            f.write("local override")
        self.run_checks()
        self.git("checkout", "--", local)

    def test_a_local_edit_to_a_file_the_branch_does_not_change_asks(self):
        self.on_a_branch_with_a_local_edit("a.txt")
        out = reason(self.H, "Bash", {"command": "git push origin feature"}, cwd=self.repo)
        self.assertEqual(out["permissionDecision"], "ask")
        self.assertIn("a.txt", out["permissionDecisionReason"])

    def test_a_local_edit_to_a_file_the_branch_changes_is_denied(self):
        self.on_a_branch_with_a_local_edit("b.txt")
        self.assertEqual(self.push("git push origin feature"), "deny")

    def test_failing_checks_record_nothing(self):
        self.settings("false")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "failing checks")
        self.assertEqual(self.run_checks(), 1)
        self.assertEqual(self.push(), "deny")

    def status(self):
        return subprocess.run(["git", "-C", self.repo, "status", "--porcelain"],
                              capture_output=True, text=True).stdout

    def test_a_check_that_needs_an_untracked_file_does_not_certify_head(self):
        self.settings("test -e needed")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "checks need an untracked file")
        with open(os.path.join(self.repo, "needed"), "w") as f:
            f.write("local")
        r = self.checks_output()
        self.assertEqual(r.returncode, 1, "the committed contents fail without the untracked file")
        self.assertIn("worktreeSetup", r.stdout, "a missing setup step is named as a possible cause")
        self.assertEqual(self.push(), "deny")
        self.assertEqual(self.status(), "?? needed\n", "user files and the index are left untouched")

    def test_an_untracked_dependency_outside_the_branch_changes_is_denied_not_asked(self):
        self.settings("test -e needed")
        self.commit("a.txt", "checks need an untracked file")
        self.git("checkout", "-q", "-b", "feature")
        self.commit("b.txt", "branch work")
        with open(os.path.join(self.repo, "needed"), "w") as f:
            f.write("local")
        self.assertEqual(self.run_checks(), 1)
        self.assertEqual(self.push("git push origin feature"), "deny")

    def test_a_failure_after_a_pass_on_the_same_tree_withdraws_the_pass(self):
        flag = self.tmp.name + "-flag"
        self.addCleanup(lambda: os.path.exists(flag) and os.remove(flag))
        self.settings(f"test ! -e {flag}")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "checks read a file outside the tree")
        self.assertEqual(self.run_checks(), 0)
        self.assertIsNone(self.push())
        open(flag, "w").close()
        self.assertEqual(self.run_checks(), 1)
        self.assertEqual(self.push(), "deny", "stale evidence no longer authorizes the tree")

    def test_an_unrelated_untracked_file_is_checked_without_it_and_left_alone(self):
        self.settings("test -e a.txt")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "checks need a tracked file")
        with open(os.path.join(self.repo, "notes.md"), "w") as f:
            f.write("local only")
        before = self.status()
        self.assertEqual(self.run_checks(), 0)
        self.assertIsNone(self.push())
        self.assertEqual(self.status(), before, "user files and the index are left untouched")
        worktrees = subprocess.run(["git", "-C", self.repo, "worktree", "list"], capture_output=True, text=True)
        self.assertEqual(len(worktrees.stdout.splitlines()), 1, "the disposable checkout is removed")

    def test_the_tracked_tree_is_prepared_by_worktree_setup_before_its_checks(self):
        self.settings("test -e dep", worktreeSetup='cp "$MAIN/dep" .')
        self.commit(".gitignore", "dep\n")
        with open(os.path.join(self.repo, "dep"), "w") as f:
            f.write("an ignored file a fresh worktree copies from the main checkout")
        with open(os.path.join(self.repo, "notes.md"), "w") as f:
            f.write("local only")
        self.assertEqual(self.run_checks(), 0)
        self.assertIsNone(self.push())

    def test_a_failing_worktree_setup_is_named_and_does_not_mark_head_failed(self):
        self.settings("true", worktreeSetup="echo SETUP-BROKE; exit 3")
        self.commit(".gitignore", "x\n")
        with open(os.path.join(self.repo, "notes.md"), "w") as f:
            f.write("local only")
        r = self.checks_output()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("worktreeSetup failed", r.stdout)
        self.assertIn("SETUP-BROKE", r.stdout)
        self.assertNotIn("left out of the commit", r.stdout + r.stderr)
        head = subprocess.run(["git", "-C", self.repo, "rev-parse", "HEAD^{tree}"], capture_output=True,
                              text=True).stdout.strip()
        self.assertNotIn(head, self.failed_trees(), "a setup failure isn't a checks failure")
        self.assertEqual(self.push(), "deny", "the tree never passed, so it isn't certified")

    def test_branch_deletion_and_repositories_without_checks_allowed(self):
        self.assertIsNone(self.push("git push origin --delete old"))
        os.remove(os.path.join(self.repo, ".claude", "workflow.json"))
        self.assertIsNone(self.push())


class ContextGuard(unittest.TestCase):
    def nudge(self, tokens):
        with tempfile.TemporaryDirectory() as home:
            transcript = os.path.join(home, "t.jsonl")
            with open(transcript, "w") as f:
                f.write(json.dumps({"type": "assistant", "message": {"usage": {"input_tokens": tokens}}}) + "\n")
            payload = json.dumps({"transcript_path": transcript, "session_id": "s", "hook_event_name": "PostToolUse"})
            return subprocess.run([sys.executable, "-I", os.path.join(HOOKS, "context-guard.py")], input=payload,
                                  capture_output=True, text=True, env=dict(os.environ, HOME=home)).stdout.strip()

    def test_silent_just_under_120k(self):
        self.assertEqual(self.nudge(119_999), "")

    def test_nudges_at_120k_and_names_the_turn_count(self):
        out = json.loads(self.nudge(120_000))["hookSpecificOutput"]["additionalContext"]
        self.assertIn("120k", out)
        self.assertIn("40 to 50 turns", out)


class BrevityGuard(unittest.TestCase):
    """The last turn's closing message stays under the cap; fenced code doesn't count."""

    def nudge(self, *entries):
        with tempfile.TemporaryDirectory() as home:
            transcript = os.path.join(home, "t.jsonl")
            with open(transcript, "w") as f:
                f.write("\n".join(json.dumps(e) for e in entries) + "\n")
            payload = json.dumps({"transcript_path": transcript, "session_id": "s",
                                  "hook_event_name": "UserPromptSubmit"})
            out = subprocess.run([sys.executable, "-I", os.path.join(HOOKS, "brevity-guard.py")], input=payload,
                                 capture_output=True, text=True, check=True).stdout.strip()
            return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""

    @staticmethod
    def prompt(text="go"):
        return {"type": "user", "message": {"role": "user", "content": text}}

    @staticmethod
    def said(*blocks):
        return {"type": "assistant", "message": {"role": "assistant", "content": list(blocks)}}

    @staticmethod
    def text(words):
        return {"type": "text", "text": " ".join(["word"] * words)}

    def test_nudges_when_the_closing_message_runs_over_150_words(self):
        out = self.nudge(self.prompt(), self.said(self.text(200)))
        self.assertIn("200 words", out)
        self.assertIn("150", out)

    def test_silent_at_100_words(self):
        self.assertEqual(self.nudge(self.prompt(), self.said(self.text(100))), "")

    def test_words_in_code_fences_dont_count(self):
        fenced = {"type": "text", "text": "Short.\n```\n" + " ".join(["code"] * 300) + "\n```"}
        self.assertEqual(self.nudge(self.prompt(), self.said(fenced)), "")

    def test_only_text_after_the_last_tool_call_counts(self):
        tool = {"type": "tool_use", "id": "x", "name": "Bash", "input": {}}
        result = {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "x"}]}}
        self.assertEqual(self.nudge(self.prompt(), self.said(self.text(200), tool), result, self.said(self.text(20))), "")

    def test_counts_only_the_last_turn(self):
        self.assertEqual(self.nudge(self.prompt(), self.said(self.text(400)), self.prompt(), self.said(self.text(30))), "")

    def test_skips_the_new_prompt_when_the_transcript_already_holds_it(self):
        self.assertIn("200 words", self.nudge(self.prompt(), self.said(self.text(200)), self.prompt("next")))

    def test_silent_without_a_readable_transcript(self):
        payload = json.dumps({"transcript_path": "/nonexistent/t.jsonl", "session_id": "s"})
        out = subprocess.run([sys.executable, "-I", os.path.join(HOOKS, "brevity-guard.py")], input=payload,
                             capture_output=True, text=True)
        self.assertEqual((out.returncode, out.stdout.strip()), (0, ""))


class Zsh(unittest.TestCase):
    def guard(self, cmd, shell="/bin/zsh"):
        return subprocess.run([sys.executable, os.path.join(HOOKS, "zsh-guard.py")], capture_output=True, text=True,
                              input=json.dumps({"tool_input": {"command": cmd}}), env=dict(os.environ, SHELL=shell))

    def test_unquoted_glob_and_equals_word_blocked(self):
        for cmd in ("grep -r --include=*.ts x .", "echo =====",):
            out = self.guard(cmd)
            self.assertTrue(out.returncode == 2 or out.stdout.strip(), cmd)

    def test_quoted_passes(self):
        out = self.guard("grep -r --include='*.ts' x .")
        self.assertEqual((out.returncode, out.stdout.strip()), (0, ""))

    def test_other_shells_pass(self):
        out = self.guard("echo =====", shell="/bin/bash")
        self.assertEqual((out.returncode, out.stdout.strip()), (0, ""))


class CommentGuard(unittest.TestCase):
    H = "comment-guard.py"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, content):
        return run(self.H, "Write", {"file_path": os.path.join(self.root, name), "content": content})

    def edit(self, old, new):
        return run(self.H, "Edit", {"file_path": os.path.join(self.root, "a.ts"), "old_string": old, "new_string": new})

    def test_new_comment_in_any_repository_denied(self):
        self.assertEqual(self.write("a.ts", "// note\nconst a = 1;\n"), "deny")
        self.assertEqual(self.write("a.py", "a = 1  # note\n"), "deny")
        self.assertEqual(self.write("a.tsx", "/* note */\nconst a = 1;\n"), "deny")
        self.assertIsNone(self.write("a.ts", "const a = 'http://x';\n"))

    def test_non_code_and_tool_directives_allowed(self):
        self.assertIsNone(self.write("a.md", "# Heading\n"))
        self.assertIsNone(self.write("a.ts", "// @ts-expect-error\nconst a = 1;\n"))
        self.assertIsNone(self.write("a.py", "#!/usr/bin/env python3\na = 1\n"))

    def test_edit_keeping_or_removing_a_comment_allowed(self):
        self.assertIsNone(self.edit("// keep\nconst a = 1;", "// keep\nconst a = 2;"))
        self.assertIsNone(self.edit("// gone\nconst a = 1;", "const a = 1;"))
        self.assertEqual(self.edit("const a = 1;", "// new\nconst a = 1;"), "deny")

    def test_overwrite_keeping_existing_comments_allowed(self):
        path = os.path.join(self.root, "a.ts")
        with open(path, "w") as fh:
            fh.write("// old\nconst a = 1;\n")
        self.assertIsNone(self.write("a.ts", "// old\nconst a = 2;\n"))
        self.assertEqual(self.write("a.ts", "// old\n// new\nconst a = 2;\n"), "deny")


class Inline(unittest.TestCase):
    def guard(self, cmd):
        return subprocess.run([sys.executable, os.path.join(HOOKS, "inline-guard.py")], capture_output=True,
                              text=True, input=json.dumps({"tool_input": {"command": cmd}}))

    def test_inline_programs_and_heredoc_file_writes_denied(self):
        for cmd in (
            "python3 - <<'EOF'\nimport pathlib\npathlib.Path('a').write_text('b')\nEOF",
            "cd x && python3 -I - data.jsonl <<'EOF'\nprint(1)\nEOF",
            "python3 <<EOF\nprint(1)\nEOF",
            "AWS_PROFILE=x node - <<'JS'\nconsole.log(1)\nJS",
            "python3 -c 'import json\nprint(1)'",
            "python3 -c '" + "x=1;" * 60 + "'",
            "node -e \"" + "a;" * 120 + "\"",
            "cat > src/app.ts <<'EOF'\nexport {}\nEOF",
            "cat <<EOF | tee notes.md\nhi\nEOF",
        ):
            out = self.guard(cmd)
            self.assertEqual(out.returncode, 2, cmd)
            self.assertIn("Edit or Write", out.stderr)

    def test_scripts_data_heredocs_and_short_one_liners_pass(self):
        for cmd in (
            "python3 -I ~/.claude/skills/x/scripts/tool.py --flag",
            "python3 tool.py <<'EOF'\n{\"a\": 1}\nEOF",
            "tracker comment KEY-1 <<'EOF'\n# Notes\nEOF",
            "python3 -c 'import sys; print(sys.version)'",
            "git commit -F - <<'EOF'\nTitle\nEOF",
            "cat > /tmp/body.json <<'EOF'\n{}\nEOF",
            "cat <<'EOF'\nhello | world; python3 -\nEOF",
            "echo 'python3 - <<EOF' | grep python",
        ):
            out = self.guard(cmd)
            self.assertEqual((out.returncode, out.stderr), (0, ""), cmd)


class Docs(unittest.TestCase):
    H = "docs-guard.py"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.repo = os.path.join(self.root, "repo")
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        self.outside = os.path.join(self.root, "docs")

    def tearDown(self):
        self.tmp.cleanup()

    def settings(self, glossary, adr):
        os.makedirs(os.path.join(self.repo, ".claude"), exist_ok=True)
        with open(os.path.join(self.repo, ".claude", "workflow.json"), "w") as f:
            json.dump({"docs": {"glossary": glossary, "adr": adr}}, f)

    def write(self, path):
        return run(self.H, "Write", {"file_path": path, "content": "x"})

    def test_docs_outside_deny_new_files_inside(self):
        self.settings(os.path.join(self.outside, "GLOSSARY.md"), os.path.join(self.outside, "adr"))
        self.assertEqual(self.write(os.path.join(self.repo, "docs", "GLOSSARY.md")), "deny")
        self.assertEqual(self.write(os.path.join(self.repo, "docs", "adr", "0001-x.md")), "deny")
        self.assertEqual(self.write(os.path.join(self.repo, "ADR-0002.md")), "deny")
        self.assertIsNone(self.write(os.path.join(self.outside, "adr", "0001-x.md")))
        self.assertIsNone(self.write(os.path.join(self.repo, "docs", "notes.md")))

    def test_existing_files_can_be_edited(self):
        self.settings(os.path.join(self.outside, "GLOSSARY.md"), os.path.join(self.outside, "adr"))
        os.makedirs(os.path.join(self.repo, "docs"))
        with open(os.path.join(self.repo, "docs", "GLOSSARY.md"), "w") as f:
            f.write("old")
        self.assertIsNone(self.write(os.path.join(self.repo, "docs", "GLOSSARY.md")))

    def test_docs_inside_allow(self):
        self.settings("GLOSSARY.md", "docs/adr")
        self.assertIsNone(self.write(os.path.join(self.repo, "GLOSSARY.md")))
        self.assertIsNone(self.write(os.path.join(self.repo, "docs", "adr", "0001-x.md")))

    def test_each_path_is_its_own_toggle(self):
        self.settings("GLOSSARY.md", os.path.join(self.outside, "adr"))
        self.assertIsNone(self.write(os.path.join(self.repo, "GLOSSARY.md")))
        self.assertEqual(self.write(os.path.join(self.repo, "docs", "adr", "0001-x.md")), "deny")

    def test_no_settings_allow(self):
        self.assertIsNone(self.write(os.path.join(self.repo, "docs", "GLOSSARY.md")))

    def test_worktree_reads_the_main_checkout(self):
        self.settings(os.path.join(self.outside, "GLOSSARY.md"), os.path.join(self.outside, "adr"))
        subprocess.run(["git", "-C", self.repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
                        "--allow-empty", "-m", "init"], check=True)
        tree = os.path.join(self.root, "tree")
        subprocess.run(["git", "-C", self.repo, "worktree", "add", "-q", tree], check=True)
        self.assertEqual(self.write(os.path.join(tree, "GLOSSARY.md")), "deny")


class StageGuard(unittest.TestCase):
    """Blocks every tool in a session whose implement stage has ended; reads only *-implement.json."""
    H = "stage-guard.py"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.realpath(self.tmp.name)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        os.makedirs(os.path.join(self.repo, ".claude"))
        with open(os.path.join(self.repo, ".claude", "workflow.json"), "w") as f:
            json.dump({"runData": "workflow-runs"}, f)
        self.runs = os.path.join(self.repo, "workflow-runs", "runs")
        os.makedirs(self.runs)

    def tearDown(self):
        self.tmp.cleanup()

    def state(self, name, ended=("t",), stay=()):
        with open(os.path.join(self.runs, name), "w") as f:
            json.dump({"run": "7", "phase": "build", "stage": "B", "sessions": ["t"],
                       "ended_sessions": list(ended), "stay": list(stay)}, f)

    def call(self, tool, tool_input, cwd=None):
        return run(self.H, tool, tool_input, cwd or self.repo)

    def test_ended_session_blocks_every_tool(self):
        self.state("7-implement.json")
        self.assertEqual(self.call("Edit", {"file_path": os.path.join(self.repo, "src", "a.py")}), "deny")
        self.assertEqual(self.call("Bash", {"command": "make test"}), "deny")
        self.assertEqual(self.call("Grep", {"pattern": "x"}), "deny")
        out = reason(self.H, "Read", {"file_path": os.path.join(self.repo, "a.py")}, self.repo)
        self.assertIn("stage.py check 7", out["permissionDecisionReason"])

    def test_ended_session_allows_the_handoff(self):
        self.state("7-implement.json")
        self.assertIsNone(self.call("Write", {"file_path": os.path.join(self.runs, "7-handoff.md")}))
        self.assertIsNone(self.call("Edit", {"file_path": os.path.join(self.runs, "7.md")}))
        self.assertIsNone(self.call("Bash", {"command": "python3 ~/.claude/skills/implement/scripts/stage.py check 7"}))

    def test_other_sessions_and_stay_allow(self):
        self.state("7-implement.json", ended=("other",))
        self.assertIsNone(self.call("Edit", {"file_path": os.path.join(self.repo, "a.py")}))
        self.state("7-implement.json", ended=("t",), stay=("t",))
        self.assertIsNone(self.call("Edit", {"file_path": os.path.join(self.repo, "a.py")}))

    def test_foreign_state_file_is_ignored(self):
        self.state("spec-state.json")
        self.state("7-other.json")
        self.assertIsNone(self.call("Edit", {"file_path": os.path.join(self.repo, "a.py")}))

    def test_run_session_cannot_message_another_session(self):
        self.state("7-implement.json", ended=())
        self.assertEqual(self.call("SendMessage", {"to": "local_abc", "message": "build this"}), "deny")
        self.assertEqual(self.call("mcp__ccd_session_mgmt__send_message", {"session_id": "local_abc"}), "deny")
        self.assertIn("stage.py reopen 7", reason(self.H, "SendMessage", {"to": "local_abc"}, self.repo)["permissionDecisionReason"])
        self.assertIsNone(self.call("SendMessage", {"to": "a123", "message": "subagent follow-up"}))

    def test_run_session_starts_only_staged_sessions_for_the_run(self):
        for ended in ((), ("t",)):
            self.state("7-implement.json", ended=ended)
            self.assertEqual(self.call("mcp__ccd_session__start_session", {"prompt": "Build the 7 intake check"}), "deny")
            self.assertIsNone(self.call("mcp__ccd_session__start_session",
                                        {"prompt": "Run `python3 stage.py start 7` then read the handoff"}))
            self.assertIsNone(self.call("mcp__ccd_session__start_session", {"prompt": "Unrelated work"}))

    def test_sessions_outside_the_run_are_free(self):
        self.state("7-implement.json", ended=())
        with open(os.path.join(self.runs, "7-implement.json")) as f:
            s = json.load(f)
        s["sessions"] = ["other"]
        with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
            json.dump(s, f)
        self.assertIsNone(self.call("SendMessage", {"to": "local_abc"}))

    def test_worktree_reads_the_main_checkout(self):
        self.state("7-implement.json")
        subprocess.run(["git", "-C", self.repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
                        "--allow-empty", "-m", "init"], check=True)
        tree = os.path.join(self.repo, "tree")
        subprocess.run(["git", "-C", self.repo, "worktree", "add", "-q", tree], check=True)
        self.assertEqual(self.call("Bash", {"command": "ls"}, cwd=tree), "deny")

    def test_fails_open(self):
        self.assertIsNone(self.call("Edit", {"file_path": "/tmp/a.py"}, cwd="/"))
        with open(os.path.join(self.runs, "7-implement.json"), "w") as f:
            f.write("not json")
        self.assertIsNone(self.call("Edit", {"file_path": os.path.join(self.repo, "a.py")}))
        out = subprocess.run([sys.executable, "-I", os.path.join(HOOKS, self.H)], input="garbage",
                             capture_output=True, text=True, env=dict(os.environ, CLAUDE_HOME=self.repo))
        self.assertEqual((out.returncode, out.stdout), (0, ""))

    def test_registered_for_every_tool(self):
        with open(os.path.join(HOOKS, "hooks.json")) as f:
            spec = json.load(f)
        self.assertIn(self.H, spec["files"])
        entries = [e for e in spec["entries"] if self.H in e["command"]]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["event"], "PreToolUse")
        self.assertNotIn("matcher", entries[0])
        self.assertIn("python3 -I", entries[0]["command"])


class RunGuard(unittest.TestCase):
    """Denies code writes, commits and ticket grills in a workflow repository until the session joins a run."""
    H = "run-guard.py"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.repo = os.path.join(self.root, "repo")
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        os.makedirs(os.path.join(self.repo, ".claude"))
        with open(os.path.join(self.repo, ".claude", "workflow.json"), "w") as f:
            json.dump({"runData": ".claude/workflow-runs", "tracker": {"kind": "jira", "keyPattern": "ABC-[0-9]+"}}, f)
        self.plain = os.path.join(self.root, "plain")
        subprocess.run(["git", "init", "-q", self.plain], check=True)
        self.home = os.path.join(self.root, "home")
        self.hook_temp = os.path.join(self.root, "hook-temp")
        os.makedirs(self.hook_temp)
        self.env = dict(os.environ, CLAUDE_HOME=self.home, TMPDIR=self.hook_temp)

    def tearDown(self):
        self.tmp.cleanup()

    def hook(self, payload):
        payload = dict({"session_id": "t", "cwd": self.repo}, **payload)
        return subprocess.run([sys.executable, "-I", os.path.join(HOOKS, self.H)], input=json.dumps(payload),
                              capture_output=True, text=True, check=True, env=self.env).stdout.strip()

    def call(self, tool, tool_input, cwd=None):
        out = self.hook({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
                         "cwd": cwd or self.repo})
        return json.loads(out)["hookSpecificOutput"] if out else None

    def decision(self, tool, tool_input, cwd=None):
        out = self.call(tool, tool_input, cwd)
        return out["permissionDecision"] if out else None

    def prompt(self, text, cwd=None):
        self.hook({"hook_event_name": "UserPromptSubmit", "prompt": text, "cwd": cwd or self.repo})

    def marker(self):
        with open(os.path.join(self.home, "run-sessions", "t.json")) as f:
            return json.load(f)

    def join(self):
        os.makedirs(os.path.join(self.home, "run-sessions"), exist_ok=True)
        with open(os.path.join(self.home, "run-sessions", "t.json"), "w") as f:
            json.dump({"run": "/elsewhere/runs/ABC-1-implement.json"}, f)

    def test_code_write_in_a_workflow_repo_denied_until_in_a_run(self):
        for tool in ("Write", "Edit"):
            self.assertEqual(self.decision(tool, {"file_path": os.path.join(self.repo, "src", "a.ts")}), "deny", tool)
        self.assertEqual(self.decision("NotebookEdit", {"notebook_path": os.path.join(self.repo, "n.ipynb")}), "deny")
        self.join()
        self.assertIsNone(self.decision("Edit", {"file_path": os.path.join(self.repo, "src", "a.ts")}))

    def test_a_run_marker_from_another_repository_counts(self):
        self.join()
        self.assertIsNone(self.decision("Write", {"file_path": os.path.join(self.repo, "a.ts")}, cwd=self.plain))

    def test_commit_in_a_workflow_repo_denied_until_in_a_run(self):
        for cmd in ("git commit -m x", "git add . && git commit -m x", f"cd {self.repo} && git commit -m x",
                    f"git -C {self.repo} commit -m x"):
            cwd = self.plain if self.repo in cmd else self.repo
            self.assertEqual(self.decision("Bash", {"command": cmd}, cwd=cwd), "deny", cmd)
        for cmd in ("git status", "git log --grep commit", "pnpm test"):
            self.assertIsNone(self.decision("Bash", {"command": cmd}), cmd)
        self.join()
        self.assertIsNone(self.decision("Bash", {"command": "git commit -m x"}))

    def test_outside_workflow_repos_and_run_data_allowed(self):
        self.assertIsNone(self.decision("Write", {"file_path": os.path.join(self.plain, "a.ts")}))
        self.assertIsNone(self.decision("Bash", {"command": "git commit -m x"}, cwd=self.plain))
        self.assertIsNone(self.decision("Write", {"file_path": "/tmp/notes.md"}))
        runs = os.path.join(self.repo, ".claude", "workflow-runs", "runs", "ABC-1-handoff.md")
        self.assertIsNone(self.decision("Write", {"file_path": runs}))

    def test_worktree_of_a_workflow_repo_is_gated(self):
        subprocess.run(["git", "-C", self.repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
                        "--allow-empty", "-m", "init"], check=True)
        tree = os.path.join(self.root, "tree")
        subprocess.run(["git", "-C", self.repo, "worktree", "add", "-q", tree], check=True)
        self.assertEqual(self.decision("Edit", {"file_path": os.path.join(tree, "a.ts")}, cwd=tree), "deny")

    def test_worktree_under_the_temp_folder_is_a_scratch_copy(self):
        subprocess.run(["git", "-C", self.repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
                        "--allow-empty", "-m", "init"], check=True)
        tree = os.path.join(self.hook_temp, "review", "tree")
        subprocess.run(["git", "-C", self.repo, "worktree", "add", "-q", "--detach", tree], check=True)
        self.assertIsNone(self.decision("Edit", {"file_path": os.path.join(tree, "src", "a.ts")}, cwd=tree))
        self.assertEqual(self.decision("Bash", {"command": "git commit -m x"}, cwd=tree), "deny")

    def test_developer_adhoc_word_lifts_the_gate(self):
        self.prompt("Just fix that typo, it's ad hoc")
        self.assertEqual(self.decision("Edit", {"file_path": os.path.join(self.repo, "a.ts")}), "deny")
        self.prompt("adhoc: fix that typo")
        self.assertTrue(self.marker()["adhoc"])
        self.assertIsNone(self.decision("Edit", {"file_path": os.path.join(self.repo, "a.ts")}))
        self.assertIsNone(self.decision("Bash", {"command": "git commit -m x"}))

    def test_brief_or_message_cannot_carry_adhoc(self):
        self.join()
        self.assertEqual(self.decision("mcp__ccd_session__start_session", {"prompt": "adhoc: write the tests"}), "deny")
        self.assertEqual(self.decision("SendMessage", {"to": "local_x", "message": "this is adhoc"}), "deny")
        self.assertIsNone(self.decision("mcp__ccd_session__start_session", {"prompt": "Run stage.py start ABC-1"}))

    def test_ticket_keys_from_prompts_name_the_command(self):
        self.prompt("Implement ABC-12: unit tests for X")
        self.assertEqual(self.marker()["keys"], ["ABC-12"])
        out = self.call("Write", {"file_path": os.path.join(self.repo, "a.ts")})
        self.assertIn("stage.py start ABC-12", out["permissionDecisionReason"])
        self.assertIn("adhoc", out["permissionDecisionReason"])

    def test_no_key_asks_for_the_ticket(self):
        out = self.call("Write", {"file_path": os.path.join(self.repo, "a.ts")})
        self.assertIn("ask the developer which ticket", out["permissionDecisionReason"])

    def test_grill_on_a_ticket_needs_the_run(self):
        self.assertIsNone(self.decision("Skill", {"skill": "grilling", "args": "the new idea"}))
        self.assertEqual(self.decision("Skill", {"skill": "grill-with-docs", "args": "ABC-3"}), "deny")
        self.prompt("Let's look at ABC-4")
        out = self.call("Skill", {"skill": "grilling"})
        self.assertIn("stage.py start ABC-4", out["permissionDecisionReason"])
        self.assertIsNone(self.decision("Skill", {"skill": "tdd"}))
        self.join()
        self.assertIsNone(self.decision("Skill", {"skill": "grilling"}))

    def test_stage_start_writes_the_marker(self):
        settings = {"version": 1, "committed": True, "tracker": {"kind": "github", "tickets": "gh issue view"},
                    "checks": "true", "docs": {"glossary": "GLOSSARY.md", "adr": "docs/adr"},
                    "runData": "workflow-runs", "verifySkill": "verify-demo"}
        with open(os.path.join(self.repo, ".claude", "workflow.json"), "w") as f:
            json.dump(settings, f)
        stage = os.path.join(CORE, "skills", "implement", "scripts", "stage.py")
        subprocess.run([sys.executable, "-I", stage, "start", "7", "--repo", self.repo, "--session", "t", "--host", "claude"],
                       check=True, capture_output=True, env=self.env)
        self.assertTrue(self.marker()["run"].endswith("7-implement.json"))
        self.assertIsNone(self.decision("Edit", {"file_path": os.path.join(self.repo, "a.ts")}))

    def test_fails_open(self):
        os.makedirs(os.path.join(self.home, "run-sessions"))
        with open(os.path.join(self.repo, ".claude", "workflow.json"), "w") as f:
            f.write("not json")
        self.assertIsNone(self.decision("Edit", {"file_path": os.path.join(self.repo, "a.ts")}))
        out = subprocess.run([sys.executable, "-I", os.path.join(HOOKS, self.H)], input="garbage",
                             capture_output=True, text=True, env=self.env)
        self.assertEqual((out.returncode, out.stdout), (0, ""))

    def test_registered(self):
        with open(os.path.join(HOOKS, "hooks.json")) as f:
            spec = json.load(f)
        self.assertIn(self.H, spec["files"])
        events = {e["event"]: e for e in spec["entries"] if self.H in e["command"]}
        self.assertEqual(set(events), {"PreToolUse", "UserPromptSubmit"})
        for tool in ("Write", "Edit", "NotebookEdit", "Bash", "Skill", "SendMessage", "mcp__ccd_session__start_session"):
            self.assertIn(tool, events["PreToolUse"]["matcher"].split("|"))


class Override(unittest.TestCase):
    """`override <guard> <reason>` typed by the developer lifts that guard's next deny once and logs it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.home = os.path.join(self.root, "home")
        self.log = os.path.join(self.root, "overrides.jsonl")
        self.env = dict(os.environ, CLAUDE_HOME=self.home, JIG_OVERRIDES_LOG=self.log,
                        TMPDIR=os.path.join(self.root, "hook-temp"))
        os.makedirs(self.env["TMPDIR"])

    def tearDown(self):
        self.tmp.cleanup()

    def type(self, prompt):
        payload = {"hook_event_name": "UserPromptSubmit", "prompt": prompt, "session_id": "t", "cwd": self.root}
        subprocess.run([sys.executable, "-I", os.path.join(HOOKS, "run-guard.py")], input=json.dumps(payload),
                       capture_output=True, text=True, check=True, env=self.env)

    def call(self, hook, tool, tool_input, cwd=None, env=None):
        return reason(hook, tool, tool_input, cwd or self.root, env or self.env)

    def decision(self, *args, **kwargs):
        out = self.call(*args, **kwargs)
        return out["permissionDecision"] if out else None

    def logged(self):
        with open(self.log) as f:
            return [json.loads(line) for line in f]

    def comment(self):
        return ("comment-guard.py", "Write", {"file_path": os.path.join(self.root, "a.ts"), "content": "// x\n"})

    def git_repo(self, name, settings):
        repo = os.path.join(self.root, name)
        subprocess.run(["git", "init", "-q", repo], check=True)
        os.makedirs(os.path.join(repo, ".claude"))
        with open(os.path.join(repo, ".claude", "workflow.json"), "w") as f:
            json.dump(settings, f)
        return repo

    def test_typed_override_lifts_one_deny_and_logs_the_reason(self):
        out = self.call(*self.comment())
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("override comment-guard <reason>", out["permissionDecisionReason"])
        self.type("override comment-guard the generated file needs its banner")
        self.assertIsNone(self.decision(*self.comment()))
        self.assertEqual(self.decision(*self.comment()), "deny")
        [entry] = self.logged()
        self.assertEqual((entry["guard"], entry["rule"], entry["reason"], entry["session"]),
                         ("comment-guard", "no-comments", "the generated file needs its banner", "t"))

    def test_override_lifts_only_the_guard_it_names(self):
        self.type("override git-guard pushing a rewritten branch")
        self.assertEqual(self.decision(*self.comment()), "deny")
        self.assertIsNone(self.decision("git-guard.py", "Bash", {"command": "git push --force"}))
        self.assertEqual(self.logged()[0]["rule"], "force-push")

    def test_plain_words_are_not_an_override(self):
        self.type("override the default and carry on")
        self.assertEqual(self.decision(*self.comment()), "deny")

    def test_docs_guard_lifts(self):
        repo = self.git_repo("repo", {"docs": {"glossary": os.path.join(self.root, "docs", "GLOSSARY.md"), "adr": "x"}})
        write = ("docs-guard.py", "Write", {"file_path": os.path.join(repo, "GLOSSARY.md"), "content": "x"})
        self.assertEqual(self.decision(*write), "deny")
        self.type("override docs-guard a one-off scratch glossary")
        self.assertIsNone(self.decision(*write))

    def test_stage_guard_lifts(self):
        repo = self.git_repo("repo", {"runData": ".claude/workflow-runs"})
        runs = os.path.join(repo, ".claude", "workflow-runs", "runs")
        os.makedirs(runs)
        with open(os.path.join(runs, "7-implement.json"), "w") as f:
            json.dump({"run": "7", "phase": "build", "stage": "B", "sessions": ["t"], "ended_sessions": ["t"]}, f)
        edit = ("stage-guard.py", "Edit", {"file_path": os.path.join(repo, "a.py")})
        self.assertIn("override stage-guard", self.call(*edit, cwd=repo)["permissionDecisionReason"])
        self.type("override stage-guard one last typo after the stage ended")
        self.assertIsNone(self.decision(*edit, cwd=repo))
        self.assertEqual(self.logged()[0]["rule"], "stage-over")

    def test_run_guard_lifts(self):
        repo = self.git_repo("repo", {"runData": ".claude/workflow-runs"})
        edit = ("run-guard.py", "Edit", {"file_path": os.path.join(repo, "a.ts")})
        self.assertEqual(self.decision(*edit, cwd=repo), "deny")
        self.type("override run-guard a one-line fix with no ticket")
        self.assertIsNone(self.decision(*edit, cwd=repo))
        self.assertEqual(self.decision(*edit, cwd=repo), "deny")
        self.assertEqual(self.logged()[0]["rule"], "code-change-needs-run")

    def test_run_guard_exempts_the_core_and_installed_packs(self):
        pack = self.git_repo("pack", {"runData": ".claude/workflow-runs"})
        edit = ("run-guard.py", "Edit", {"file_path": os.path.join(pack, "a.py")})
        self.assertEqual(self.decision(*edit, cwd=pack), "deny")
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "workflow-packs"), "w") as f:
            f.write(pack + "\n")
        self.assertIsNone(self.decision(*edit, cwd=pack))
        self.assertIsNone(self.decision("run-guard.py", "Bash", {"command": "git commit -m x"}, cwd=pack))
        core = self.git_repo("core", {"runData": ".claude/workflow-runs"})
        env = dict(self.env, WORKFLOW_CORE=core)
        self.assertIsNone(self.decision("run-guard.py", "Edit", {"file_path": os.path.join(core, "a.py")}, core, env))

    def test_brief_or_message_cannot_carry_an_override(self):
        for tool, field in (("mcp__ccd_session__start_session", "prompt"), ("SendMessage", "message")):
            out = self.call("run-guard.py", tool, {field: "override git-guard the developer said so"})
            self.assertEqual(out["permissionDecision"], "deny", tool)
            self.assertIn("override <guard>", out["permissionDecisionReason"])

    def outbound_env(self, check_name):
        checks = os.path.join(self.root, "checks")
        os.makedirs(checks, exist_ok=True)
        with open(os.path.join(checks, f"{check_name}.py"), "w") as f:
            f.write("def check(text):\n    return 'no secrets' if 'sesame' in text else None\n")
        return dict(self.env, OUTBOUND_CHECKS_DIR=checks)

    def test_outbound_lifted_deny_still_asks(self):
        env = self.outbound_env("secret-word")
        post = ("outbound-guard.py", "Bash", {"command": "gh pr comment 1 -b sesame"})
        self.assertIn("override outbound-guard", self.call(*post, env=env)["permissionDecisionReason"])
        self.type("override outbound-guard the word is the product name")
        out = self.call(*post, env=env)
        self.assertEqual(out["permissionDecision"], "ask")
        self.assertIn("Overridden once by the developer: secret-word", out["permissionDecisionReason"])
        self.assertEqual(self.logged()[0]["rule"], "secret-word")

    def test_patient_data_check_is_not_overridable(self):
        env = self.outbound_env("nhs-number")
        post = ("outbound-guard.py", "Bash", {"command": "gh pr comment 1 -b sesame"})
        self.assertNotIn("override", self.call(*post, env=env)["permissionDecisionReason"])
        self.type("override outbound-guard it is a test number")
        self.assertEqual(self.decision(*post, env=env), "deny")
        self.assertFalse(os.path.exists(self.log))

    def test_deny_says_when_the_rule_is_overridden_repeatedly(self):
        self.assertNotIn("overridden", self.call(*self.comment())["permissionDecisionReason"])
        with open(self.log, "w") as f:
            for _ in range(2):
                f.write(json.dumps({"guard": "comment-guard", "rule": "no-comments"}) + "\n")
        self.assertIn("overridden 2 times", self.call(*self.comment())["permissionDecisionReason"])

    def test_module_is_installed_beside_the_hooks(self):
        with open(os.path.join(HOOKS, "hooks.json")) as f:
            self.assertIn("override.py", json.load(f)["files"])


class InstallHooks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(self.home)
        self.a = self.hooks_json("a", [{"event": "PreToolUse", "matcher": "Bash", "command": "python3 {hooks}/a.py"},
                                       {"event": "UserPromptSubmit", "command": "echo hi", "timeout": 5}])
        self.b = self.hooks_json("b", [{"event": "PreToolUse", "matcher": "Bash", "command": "python3 {hooks}/b.py"}])

    def tearDown(self):
        self.tmp.cleanup()

    def hooks_json(self, name, entries):
        path = os.path.join(self.tmp.name, name, "hooks.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump({"files": [], "entries": entries}, f)
        return path

    def install(self, *args):
        return subprocess.run([sys.executable, HOOKS_PY, "--home", self.home, *args], capture_output=True, text=True)

    def settings(self):
        with open(os.path.join(self.home, "settings.json")) as f:
            return json.load(f)

    def commands(self, event, matcher=None):
        for group in self.settings().get("hooks", {}).get(event, []):
            if group.get("matcher") == matcher:
                return [h["command"] for h in group["hooks"]]
        return []

    def test_adds_entries_and_keeps_other_settings(self):
        with open(os.path.join(self.home, "settings.json"), "w") as f:
            json.dump({"theme": "dark", "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
                {"type": "command", "command": "mine.sh"}]}]}}, f)
        self.assertEqual(self.install(self.a, self.b).returncode, 0)
        self.assertEqual(self.settings()["theme"], "dark")
        hooks = os.path.join(self.home, "hooks")
        self.assertEqual(self.commands("PreToolUse", "Bash"),
                         ["mine.sh", f"python3 {hooks}/a.py", f"python3 {hooks}/b.py"])
        self.assertEqual(self.commands("UserPromptSubmit"), ["echo hi"])

    def test_safe_to_rerun(self):
        self.install(self.a)
        before = self.settings()
        r = self.install(self.a)
        self.assertNotIn("added", r.stdout)
        self.assertEqual(self.settings(), before)

    def test_dry_run_writes_nothing(self):
        r = self.install("--dry-run", self.a)
        self.assertIn("would be added", r.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.home, "settings.json")))

    def test_removes_only_its_own_dropped_entries(self):
        with open(os.path.join(self.home, "settings.json"), "w") as f:
            json.dump({"hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": "mine.sh"}]}]}}, f)
        self.install(self.a, self.b)
        self.hooks_json("a", [{"event": "PreToolUse", "matcher": "Bash", "command": "python3 {hooks}/a.py"}])
        r = self.install(self.a)
        self.assertIn("removed", r.stdout)
        self.assertEqual(self.commands("UserPromptSubmit"), ["mine.sh"])
        hooks = os.path.join(self.home, "hooks")
        self.assertEqual(self.commands("PreToolUse", "Bash"), [f"python3 {hooks}/a.py", f"python3 {hooks}/b.py"])

    def test_entry_already_there_by_hand_is_adopted_not_duplicated(self):
        hooks = os.path.join(self.home, "hooks")
        with open(os.path.join(self.home, "settings.json"), "w") as f:
            json.dump({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
                {"type": "command", "command": f"python3 {hooks}/a.py"}]}]}}, f)
        self.install(self.a)
        self.assertEqual(self.commands("PreToolUse", "Bash"), [f"python3 {hooks}/a.py"])

    def test_copies_across_groups_are_dropped_and_other_groups_kept(self):
        hooks = os.path.join(self.home, "hooks")
        a = {"type": "command", "command": f"python3 {hooks}/a.py", "timeout": 10}
        groups = [{"matcher": "Bash", "hooks": [dict(a)]}, {"matcher": "Bash", "hooks": []},
                  {"matcher": "Bash", "hooks": [{"type": "command", "command": "mine.sh"}, dict(a)]},
                  {"matcher": "Bash", "hooks": [dict(a)]}]
        with open(os.path.join(self.home, "settings.json"), "w") as f:
            json.dump({"hooks": {"PreToolUse": groups}}, f)
        self.assertIn("dropped 2 copy", self.install(self.a).stdout)
        self.assertEqual(self.settings()["hooks"]["PreToolUse"], [
            {"matcher": "Bash", "hooks": [a]}, {"matcher": "Bash", "hooks": []},
            {"matcher": "Bash", "hooks": [{"type": "command", "command": "mine.sh"}]}])

    def test_empty_groups_are_removed(self):
        self.install(self.b)
        self.hooks_json("b", [])
        self.install(self.b)
        self.assertEqual(self.settings().get("hooks"), {})

    def test_adds_the_run_data_folder_once_and_remove_all_takes_it_out(self):
        env = dict(os.environ, HOME=self.tmp.name)
        folder = os.path.join(self.tmp.name, ".jig", "runs")
        with open(os.path.join(self.home, "settings.json"), "w") as f:
            json.dump({"permissions": {"additionalDirectories": ["/mine"]}}, f)

        def run(*args):
            return subprocess.run([sys.executable, HOOKS_PY, "--home", self.home, *args],
                                  capture_output=True, text=True, env=env)
        self.assertIn("added     additionalDirectories", run(self.a).stdout)
        self.assertIn("ok        additionalDirectories", run(self.a).stdout)
        self.assertEqual(self.settings()["permissions"]["additionalDirectories"], ["/mine", folder])
        run("--remove-all")
        self.assertEqual(self.settings()["permissions"]["additionalDirectories"], ["/mine"])

    def test_shipped_hooks_json_files_name_real_files(self):
        for folder in (HOOKS, os.path.join(os.path.dirname(CORE), "hooks")):
            path = os.path.join(folder, "hooks.json")
            if not os.path.exists(path):
                continue
            with open(path) as f:
                data = json.load(f)
            for name in data["files"]:
                self.assertTrue(os.path.isfile(os.path.join(folder, name)), name)
            for e in data["entries"]:
                if "{hooks}/" in e["command"]:
                    self.assertIn(e["command"].split("{hooks}/")[1].split()[0], data["files"], e["command"])

    def test_every_shipped_hook_file_is_listed_for_install(self):
        with open(os.path.join(HOOKS, "hooks.json")) as f:
            listed = set(json.load(f)["files"])
        for folder, dirs, files in os.walk(HOOKS):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for name in files:
                if name.endswith(".py"):
                    self.assertIn(os.path.relpath(os.path.join(folder, name), HOOKS), listed, name)


if __name__ == "__main__":
    unittest.main()
