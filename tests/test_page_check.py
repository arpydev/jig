"""Tests for scripts/page_check.py, on a stand-in browser: what it checks, saves and says."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(CORE, "scripts")]
import jig_binary  # noqa: E402
import page_check  # noqa: E402

SCRIPT = os.path.join(CORE, "scripts", "page_check.py")
STAND_IN = os.path.join(HERE, "fixtures", "page-check", "browser")
BUILT = os.path.isfile(os.path.join(CORE, "ui", "dist", "index.html"))


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(tmp.name, "my shop")
        self.shots = os.path.join(tmp.name, "shots")
        os.makedirs(os.path.join(self.repo, ".git"))

    def check(self, browser=STAND_IN, found=None, pages=()):
        env = {**os.environ, "PAGE_CHECK_BROWSER": browser, "STAND_IN": json.dumps(found if found is not None else {})}
        return subprocess.run([sys.executable, SCRIPT, "--jig", jig_binary.BINARY, "--shots", self.shots, *pages],
                              cwd=self.repo, capture_output=True, text=True, env=env, timeout=120)


@unittest.skipUnless(BUILT, "the page isn't built")
class WithABrowser(Case):
    @classmethod
    def setUpClass(cls):
        jig_binary.setUpModule()

    def test_every_page_is_checked_and_drawn_in_both_themes_narrow_and_wide(self):
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        drawn = {}
        for name in os.listdir(self.shots):
            with open(os.path.join(self.shots, name)) as f:
                drawn[name] = f.read()
        self.assertEqual(drawn, {
            "home-light-390.png": "390,1234", "home-light-1280.png": "1280,1234",
            "home-dark-390.png": "390,1234", "home-dark-1280.png": "1280,1234",
            "roadmap-light-390.png": "390,1234", "roadmap-light-1280.png": "1280,1234",
            "roadmap-dark-390.png": "390,1234", "roadmap-dark-1280.png": "1280,1234"})
        self.assertIn(self.shots, r.stdout)

    def test_an_agent_can_still_check_the_page(self):
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "s1", "CODEX_THREAD_ID": "t1"}):
            r = self.check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_page_no_link_leads_to_can_be_named(self):
        r = self.check(pages=["components"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("components-dark-390.png", os.listdir(self.shots))

    def test_pages_are_shown_under_their_own_policy_with_the_check_allowed_to_frame_them(self):
        sent = os.path.join(self.repo, "policy")
        r = self.check(found={"policy": sent})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(sent) as f:
            policy = f.read()
        self.assertIn("default-src 'none'; script-src 'self';", policy)
        self.assertTrue(policy.endswith("frame-ancestors 'self'"), policy)

    def test_a_violation_fails_the_check_and_says_where(self):
        r = self.check(found={"violations": ["color-contrast (serious): .muted"]})
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("roadmap-dark-390: color-contrast (serious): .muted", r.stdout)

    def test_a_theme_that_did_not_apply_fails_the_check(self):
        r = self.check(found={"theme": "light"})
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("home-dark-1280: shown in the light theme", r.stdout)
        self.assertNotIn("home-light-1280: shown", r.stdout)

    def test_a_page_whose_data_did_not_load_fails_the_check(self):
        r = self.check(found={"loads": "/p/my%20shop/nothing.json"})
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("/p/my%20shop/nothing.json: 404 No such page.", r.stdout)

    def test_being_stopped_leaves_nothing_running_or_behind(self):
        temp, waiting = os.path.join(self.repo, "tmp"), os.path.join(self.repo, "waiting")
        os.makedirs(temp)
        env = {**os.environ, "PAGE_CHECK_BROWSER": STAND_IN, "STAND_IN": json.dumps({"waits": waiting}), "TMPDIR": temp}
        with subprocess.Popen([sys.executable, SCRIPT, "--jig", jig_binary.BINARY, "--shots", self.shots],
                              cwd=self.repo, env=env, start_new_session=True) as run:
            self.assertTrue(self.soon(lambda: os.path.exists(waiting)))
            run.terminate()
        self.assertEqual(os.listdir(temp), [])
        self.assertTrue(self.soon(lambda: self.gone(run.pid)), "something it started is still running")

    def soon(self, happened):
        for _ in range(500):
            if happened():
                return True
            time.sleep(0.02)
        return False

    def gone(self, group):
        try:
            os.killpg(group, 0)
        except ProcessLookupError:
            return True
        return False

    def test_a_browser_that_gives_no_result_fails_the_check(self):
        r = self.check(browser="/bin/true")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("gave no result", r.stderr)


class WithoutABrowser(Case):
    def test_it_says_what_it_needs_when_no_browser_is_found(self):
        with mock.patch.dict(os.environ, {"PATH": self.repo, "PAGE_CHECK_BROWSER": ""}), \
                mock.patch.object(page_check, "INSTALLED", ()), self.assertRaises(SystemExit) as stopped:
            page_check.main([])
        for need in ("Chrome", "Edge", "PAGE_CHECK_BROWSER"):
            self.assertIn(need, str(stopped.exception))

    def test_it_says_so_when_the_named_browser_is_missing(self):
        r = self.check(browser="/no/such/browser")
        self.assertEqual(r.returncode, 1)
        self.assertIn("/no/such/browser", r.stderr)
        self.assertIn("PAGE_CHECK_BROWSER", r.stderr)
        self.assertFalse(os.path.exists(self.shots))


if __name__ == "__main__":
    unittest.main()
