"""Tests for parallel_tests.py: each test module in its own process, failing if any module fails."""
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNNER = os.path.join(CORE, "skills", "setup-workflow", "scripts", "parallel_tests.py")


class ParallelTestsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.tests = os.path.join(self.root, "tests")
        os.makedirs(self.tests)

    def tearDown(self):
        self.tmp.cleanup()

    def module(self, name, body):
        with open(os.path.join(self.tests, name), "w") as f:
            f.write("import unittest\n" + textwrap.dedent(body))

    def run_tests(self, *args):
        return subprocess.run([sys.executable, RUNNER, "tests", *args], cwd=self.root, capture_output=True, text=True,
                              timeout=60)

    def test_all_passing_modules_pass_with_a_test_count(self):
        self.module("test_one.py", "class T(unittest.TestCase):\n    def test_a(self): pass\n    def test_b(self): pass\n")
        self.module("helpers.py", "VALUE = 3\n")
        self.module("test_two.py", "from helpers import VALUE\nclass T(unittest.TestCase):\n"
                                   "    def test_c(self): self.assertEqual(VALUE, 3)\n")
        r = self.run_tests()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("OK: 2 modules, 3 tests", r.stdout)

    def test_a_failing_module_fails_the_run_and_shows_its_output(self):
        self.module("test_good.py", "class T(unittest.TestCase):\n    def test_a(self): pass\n")
        self.module("test_bad.py", "class T(unittest.TestCase):\n"
                                   "    def test_sum(self): self.assertEqual(1 + 1, 3, 'sum is wrong')\n")
        self.module("test_broken.py", "import no_such_module\n")
        r = self.run_tests()
        self.assertEqual(r.returncode, 1)
        self.assertIn("sum is wrong", r.stdout)
        self.assertIn("no_such_module", r.stdout)
        self.assertIn("FAILED: test_bad, test_broken", r.stdout)
        self.assertNotIn("test_good", r.stdout.split("FAILED:")[1].split(" (")[0])

    def test_modules_run_at_the_same_time(self):
        """Each module waits for the other's flag file, so this passes only when they run at once."""
        wait = """
            import os, time
            class T(unittest.TestCase):
                def test_meet(self):
                    open(os.path.join(os.path.dirname(__file__), "{me}.flag"), "w").close()
                    other = os.path.join(os.path.dirname(__file__), "{other}.flag")
                    deadline = time.time() + 3
                    while not os.path.exists(other) and time.time() < deadline:
                        time.sleep(0.05)
                    self.assertTrue(os.path.exists(other))
            """
        self.module("test_left.py", wait.format(me="left", other="right"))
        self.module("test_right.py", wait.format(me="right", other="left"))
        r = self.run_tests("-j", "2")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for flag in ("left.flag", "right.flag"):
            os.remove(os.path.join(self.tests, flag))
        self.assertEqual(self.run_tests("-j", "1").returncode, 1, "one process can't run both at once")

    def test_the_shards_together_run_every_module_once(self):
        for i in range(5):
            self.module(f"test_m{i}.py", """
                class T(unittest.TestCase):
                    def test_a(self):
                        with open(__file__ + ".ran", "a") as f:
                            f.write("x")
                """)
        for shard, modules in (("1/3", 2), ("2/3", 2), ("3/3", 1)):
            r = self.run_tests("--shard", shard)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn(f"OK: {modules} modules", r.stdout)
        for i in range(5):
            with open(os.path.join(self.tests, f"test_m{i}.py.ran")) as f:
                self.assertEqual(f.read(), "x")

    def test_a_shard_that_does_not_exist_or_is_empty_fails(self):
        self.module("test_one.py", "class T(unittest.TestCase):\n    def test_a(self): pass\n")
        for shard in ("0/3", "4/3", "1", "a/b", "2/2"):
            self.assertNotEqual(self.run_tests("--shard", shard).returncode, 0, shard)

    def test_a_folder_with_no_test_modules_fails(self):
        r = self.run_tests()
        self.assertEqual(r.returncode, 1)
        self.assertIn("no test modules", r.stderr)

    def test_the_summary_names_the_five_slowest_modules_with_their_seconds(self):
        for i in range(6):
            self.module(f"test_m{i}.py", "class T(unittest.TestCase):\n    def test_a(self): pass\n")
        self.module("test_slow.py", "import time\nclass T(unittest.TestCase):\n"
                                    "    def test_a(self): time.sleep(1.0)\n")
        r = self.run_tests()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        slowest = r.stdout.split("slowest:")[1].strip().rstrip(")").split(", ")
        self.assertEqual(len(slowest), 5)
        name, seconds = slowest[0].rsplit(" ", 2)[0], float(slowest[0].rsplit(" ", 2)[1])
        self.assertEqual(name, "test_slow")
        self.assertGreaterEqual(seconds, 1.0)
        self.assertTrue(all(s.endswith(" s") for s in slowest))


if __name__ == "__main__":
    unittest.main()
