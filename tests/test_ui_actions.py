"""The one action on the `jig ui` page: resuming a run, with the fake host and the real `jig resume --background`."""
import http.client
import json
import os
import re
import socket
import signal
import subprocess
import unittest
from urllib.parse import urlsplit

from fake_host import BINARY, build
from ticket_project import Tickets, judged


def setUpModule():
    build()


class Page(Tickets):
    def serve(self, **env):
        self.server = subprocess.Popen([BINARY, "ui"], cwd=self.root, env={**self.env, "BROWSER": "true", **env},
                                       stdout=subprocess.PIPE, text=True, start_new_session=True)
        self.addCleanup(self.stop)
        url = urlsplit(re.search(r"http://\S+", self.server.stdout.readline()).group())
        self.address, self.home_page = url.netloc, url.path
        self.used = f"{url.path}?{url.query}"
        status, headers, _ = self.ask("GET", self.used)
        self.assertEqual(status, 303)
        self.cookie = headers["Set-Cookie"].split(";")[0]
        self.key = headers["Location"].partition("#key=")[2]

    def stop(self):
        if self.server.poll() is None:
            self.server.send_signal(signal.SIGINT)
            self.server.wait(timeout=10)
        self.server.stdout.close()

    def ask(self, method, path, **headers):
        connection = http.client.HTTPConnection(self.address, timeout=10)
        connection.request(method, path, headers=headers)
        reply = connection.getresponse()
        body = reply.read().decode()
        connection.close()
        return reply.status, reply.headers, body

    def read(self, method, page):
        headers = {"Cookie": self.cookie, "Jig-Action-Key": self.key}
        status, _, body = self.ask(method, self.home_page + page, **headers)
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def press(self, run="7"):
        return self.read("POST", f"runs/{run}/resume")

    def action(self, run="7"):
        return self.read("GET", f"runs/{run}/action.json")

    def ended(self, run="7"):
        self.wait_for(lambda: self.action(run)["state"] != "running")
        return self.action(run)


class Resume(Page):
    def test_a_press_runs_the_next_stage_once_and_the_run_moves_on(self):
        self.grill_and_plan()
        self.serve()
        self.assertEqual(self.action(), {"state": "idle"})
        self.assertEqual(self.press(), {"state": "running"})
        done = self.ended()
        self.assertEqual((done["state"], done["ok"], len(self.calls())), ("done", True, 1), done)
        self.assertIn("The review phase waits for your yes", done["said"])
        checkpoint = self.state()["checkpoint"]
        self.assertEqual((checkpoint["phase"], checkpoint["status"]), ("review", "waiting"))

    def test_a_refusal_is_the_commands_own_words_and_changes_nothing(self):
        self.spec_run()
        with open(self.run_file("s9-state.json")) as f:
            before = f.read()
        said = self.piped("resume", "--background", "--", "s9").stderr.strip()
        self.serve()
        self.press("s9")
        self.assertEqual(self.ended("s9"), {"state": "done", "ok": False, "said": said})
        with open(self.run_file("s9-state.json")) as f:
            self.assertEqual((f.read(), self.calls()), (before, []))

    def test_the_page_never_passes_a_yes(self):
        self.grill_and_plan()
        self.serve()
        self.press()
        first = self.ended()
        before = self.state()
        self.press()
        self.assertEqual((self.ended(), self.state(), len(self.calls())), (first, before, 1))

    def test_a_result_goes_once_the_run_has_moved_on_without_the_page(self):
        self.grill_and_plan()
        self.serve()
        self.press()
        self.assertEqual(self.ended()["state"], "done")
        self.says("7", "--approved", "review")
        self.assertEqual(self.action(), {"state": "idle"})

    def test_a_refusal_goes_once_the_session_it_names_has_ended(self):
        self.ticket_run(phase="build", sessions=("theirs",))
        self.serve()
        self.press()
        self.assertIn("held by session theirs", self.ended()["said"])
        self.set_state(ended_sessions=["theirs"])
        self.assertEqual(self.action(), {"state": "idle"})

    def test_a_result_outlives_a_moment_when_the_run_cannot_be_read(self):
        self.ticket_run(phase="build", sessions=("theirs",))
        self.serve()
        self.press()
        first, file = self.ended(), self.run_file("7-implement.json")
        os.rename(file, file + ".away")
        self.assertEqual(self.action(), first)
        os.rename(file + ".away", file)
        self.assertEqual(self.action(), first)

    def test_a_run_resumed_in_the_terminal_first_is_refused(self):
        self.ticket_run(phase="build", sessions=())
        self.serve()
        self.open_terminal("implement", "--host", "claude", "7", FAKE_HANG="1")
        self.addCleanup(self.kill_host)
        self.wait_for(lambda: self.calls() and self.records() and self.records()[0].get("pid"))
        self.press()
        done = self.ended()
        self.assertEqual((done["ok"], len(self.calls())), (False, 1), done)
        self.assertIn("still running", done["said"])


class Slow(Page):
    def setUp(self):
        super().setUp()
        self.release = os.path.join(self.tmp, "release")
        self.grill_and_plan()
        self.serve(FAKE_HOLD=self.release)
        self.addCleanup(self.let_go)

    def let_go(self):
        with open(self.release, "w"):
            pass

    def hosted(self):
        self.wait_for(lambda: self.calls())

    def test_pressing_again_reloading_or_dropping_the_connection_runs_it_once(self):
        with socket.create_connection(("127.0.0.1", int(self.address.split(":")[1])), timeout=10) as dropped:
            dropped.sendall(f"POST {self.home_page}runs/7/resume HTTP/1.1\r\nHost: {self.address}\r\n"
                            f"Cookie: {self.cookie}\r\nJig-Action-Key: {self.key}\r\n\r\n".encode())
        self.hosted()
        self.assertEqual(self.press(), {"state": "running"}, "pressed again")
        self.ask("GET", f"{self.home_page}runs/7", Cookie=self.cookie)
        self.assertEqual(self.action(), {"state": "running"}, "reloaded")
        self.let_go()
        self.assertTrue(self.ended()["ok"])
        self.assertEqual(len(self.calls()), 1)

    def test_a_stage_carries_on_when_the_page_stops_and_its_report_is_saved(self):
        self.press()
        self.hosted()
        os.killpg(self.server.pid, signal.SIGINT)
        self.server.wait(timeout=10)
        self.let_go()
        self.wait_for(lambda: self.state().get("checkpoint", {}).get("phase") == "review")
        self.wait_for(lambda: self.record_of_the_stage().get("result"))
        self.assertIn("The review phase waits", self.says("7"))

    def record_of_the_stage(self):
        return next((record for record in self.records() if record.get("result")), {})


class Keys(Page):
    def test_an_action_needs_the_cookie_and_the_second_key_from_this_page(self):
        self.ticket_run(phase="build", sessions=())
        self.serve()
        self.assertRegex(self.key, r"^[0-9a-f]{32}$")
        self.assertNotIn(self.key, self.cookie)
        press, keyed = f"{self.home_page}runs/7/resume", {"Cookie": self.cookie, "Jig-Action-Key": self.key}
        refused = {
            "the cookie alone": {"Cookie": self.cookie},
            "the key alone": {"Jig-Action-Key": self.key},
            "a wrong key": {**keyed, "Jig-Action-Key": "0" * 32},
            "another origin": {**keyed, "Origin": "http://127.0.0.1:1"},
        }
        for case, headers in refused.items():
            with self.subTest(case):
                self.assertEqual(self.ask("POST", press, **headers)[0], 403)
        self.assertEqual(self.ask("GET", press, **keyed)[0], 404, "an action by reading")
        status, _, body = self.ask("PUT", press, **keyed)
        self.assertEqual((status, body), (405, "jig ui has no such action.\n"))
        self.assertEqual(self.ask("POST", "/p/other/runs/7/resume", **keyed)[0], 404, "another project")
        self.assertEqual(self.action(), {"state": "idle"})
        self.assertEqual(self.calls(), [])

    def test_the_guard_knows_the_link_cookie_and_key_this_page_uses(self):
        self.serve()
        port = self.address.split(":")[1]
        for call in (f"open http://{self.address}{self.home_page}", f"open '{self.used.partition('?')[2]}'",
                     f"curl -b '{self.cookie}' localhost:{port}", f"open '#key={self.key}'"):
            with self.subTest(call):
                self.assertEqual(judged("page-guard", "s1", call, env=self.env)[0], "deny")

    def test_a_used_link_says_to_stop_if_you_did_not_open_it(self):
        self.serve()
        status, _, body = self.ask("GET", self.used)
        self.assertEqual(status, 403)
        self.assertIn("stop `jig ui`", body)
        self.assertNotIn("stop `jig ui`", self.ask("GET", self.home_page)[2])


if __name__ == "__main__":
    unittest.main()
