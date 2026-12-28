"""Tests for the runs `jig ui` serves: the same answers as `jig runs` and `jig status`, read again on every request."""
import http.client
import json
import os
import re
import signal
import subprocess
import sys
import unittest
from urllib.parse import urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_runs import spec, ticket  # noqa: E402
from test_status import BINARY, SESSION, Repo, everything, setUpModule  # noqa: E402, F401

STARTS = ("claude", "codex", "gh", "npm", "node", "xdg-open", "open")


class Served(Repo):
    def setUp(self):
        super().setUp()
        for name in os.listdir(self.runs):
            os.remove(os.path.join(self.runs, name))
        self.save("1-implement.json", ticket(title="One", settings={"checks": {"command": "x"}}, startCommit="aaa"))
        self.save("s-state.json", spec("running"))
        self.record_programs()
        self.start()

    def record_programs(self):
        folder = os.path.join(self.tmp, "programs")
        self.called = os.path.join(self.tmp, "called")
        os.makedirs(folder)
        for name in STARTS:
            path = os.path.join(folder, name)
            with open(path, "w") as f:
                f.write(f'#!/bin/sh\necho "{name} $*" >> "{self.called}"\n')
            os.chmod(path, 0o755)
        self.env.update(PATH=f"{folder}{os.pathsep}{self.env['PATH']}", BROWSER="true")

    def start(self):
        self.server = subprocess.Popen([BINARY, "ui"], cwd=self.root, env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(self.stop, self.server)
        url = urlsplit(re.search(r"http://\S+", self.server.stdout.readline()).group())
        self.address, self.cookie = url.netloc, None
        _, headers, _ = self.get(f"{url.path}?{url.query}")
        self.home_page, self.cookie = url.path, headers["Set-Cookie"].split(";")[0]

    @staticmethod
    def stop(server):
        if server.poll() is None:
            server.send_signal(signal.SIGINT)
            server.wait(timeout=10)
        server.stdout.close()

    def get(self, path):
        connection = http.client.HTTPConnection(self.address, timeout=10)
        connection.request("GET", path, headers={"Cookie": self.cookie} if self.cookie else {})
        reply = connection.getresponse()
        body = reply.read().decode()
        connection.close()
        return reply.status, reply.headers, body

    def read(self, page):
        status, _, body = self.get(self.home_page + page)
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def test_the_list_and_each_run_are_what_the_commands_print(self):
        self.assertEqual(self.read("runs.json"), json.loads(self.jig_says("runs")))
        for run in ("1", "s"):
            self.assertEqual(self.read(f"runs/{run}/status.json"), self.json(run))

    def test_a_run_moved_on_in_the_terminal_shows_at_once(self):
        tree = os.path.join(self.tmp, "tree")
        self.ok(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "init"])
        self.ok(["git", "worktree", "add", "-q", "-b", "b", tree])
        owner = {"host": "claude", "branch": "b", "worktree": tree}
        self.save("2-implement.json", ticket(phase="deploy", sessions=[SESSION], owner=owner))
        self.assertEqual(self.read("runs/2/status.json")["phase"], "deploy")
        self.ok([BINARY, "advance", "2", "verify"], cwd=tree)
        self.assertEqual(self.read("runs/2/status.json")["phase"], "verify")
        shown = {run["run"]: run for run in self.read("runs.json")["runs"]}
        self.assertEqual((shown["2"]["state"], shown["2"]["phase"]), ("in-session", "verify"))

    def test_reloading_and_restarting_show_the_same_and_start_nothing(self):
        before = everything(self.root)
        pages = ("runs.json", "runs/1/status.json", "runs/s/status.json")
        first = [self.read(page) for page in pages]
        self.assertEqual([self.read(page) for page in pages], first)
        self.stop(self.server)
        self.start()
        self.assertEqual([self.read(page) for page in pages], first)
        self.assertEqual(everything(self.root), before)
        self.assertFalse(os.path.exists(self.called), "a program was started")

    def test_a_run_that_cannot_be_read_says_why(self):
        with open(os.path.join(self.runs, "cut-state.json"), "w") as f:
            f.write('{"tickets": {')
        for run, why in (("cut", "is not valid JSON"), ("none", "no run none"), ("a%20b", "not a run name")):
            with self.subTest(run):
                status, _, body = self.get(f"{self.home_page}runs/{run}/status.json")
                self.assertEqual(status, 404)
                self.assertIn(why, body)

    def test_a_run_address_reaches_no_file(self):
        for path in ("runs/%2e%2e%2fgrades/status.json", "runs/../grades.md", "runs/1/other", "runs/"):
            with self.subTest(path):
                self.assertEqual(self.get(self.home_page + path)[0], 404)

    def test_the_list_and_a_run_have_a_page(self):
        home = self.get(self.home_page)
        for page in ("runs", "runs/1"):
            shown = self.get(self.home_page + page)
            self.assertEqual((shown[0], shown[2]), (home[0], home[2]))

    def test_a_project_without_settings_says_so(self):
        os.rename(os.path.join(self.root, ".claude", "workflow.json"), os.path.join(self.tmp, "away.json"))
        status, _, body = self.get(f"{self.home_page}runs.json")
        self.assertEqual(status, 500)
        self.assertIn("no settings", body)


if __name__ == "__main__":
    unittest.main()
