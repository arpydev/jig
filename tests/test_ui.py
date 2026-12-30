"""Tests for `jig ui`: where it listens, what it refuses, and what it serves."""
import http.client
import os
import re
import resource
import select
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.parse import quote, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import jig_binary  # noqa: E402

BINARY, setUpModule = jig_binary.BINARY, jig_binary.setUpModule
BUILT = os.path.isfile(os.path.join(os.path.dirname(HERE), "ui", "dist", "index.html"))
PROJECT = "my shop"


class Server(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        repo = os.path.join(tmp.name, PROJECT)
        os.makedirs(os.path.join(repo, ".git"))
        self.opened = os.path.join(tmp.name, "opened")
        browser = os.path.join(tmp.name, "browser")
        with open(browser, "w") as f:
            f.write(f'#!/bin/sh\nps -o pgid= -p $$ > "{self.opened}.group"\n'
                    f'printf %s "$1" > "{self.opened}.new" && mv "{self.opened}.new" "{self.opened}"\n')
        os.chmod(browser, 0o755)
        self.repo, self.env = repo, {"PATH": "/usr/bin:/bin", "HOME": tmp.name, "BROWSER": browser}
        self.process = subprocess.Popen([BINARY, "ui"], cwd=repo, stdout=subprocess.PIPE, text=True, env=self.env)
        self.addCleanup(self.stop)
        self.said = self.process.stdout.readline()
        self.link = re.search(r"http://\S+", self.said).group()
        url = urlsplit(self.link)
        self.port, self.code = url.port, url.query.removeprefix("code=")
        self.project = f"/p/{quote(PROJECT)}/"

    def stop(self):
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGINT)
            self.process.wait(timeout=10)
        self.process.stdout.close()

    def get(self, path, method="GET", host=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        connection.putrequest(method, path, skip_host=True)
        connection.putheader("Host", host or f"127.0.0.1:{self.port}")
        for name, value in headers.items():
            connection.putheader(name, value)
        connection.endheaders()
        response = connection.getresponse()
        body = response.read().decode("utf-8", "replace")
        connection.close()
        return response.status, dict(response.getheaders()), body

    def key(self):
        status, headers, _ = self.get(f"{self.project}?code={self.code}")
        self.assertEqual((status, headers["Location"].partition("#")[0]), (303, self.project))
        cookie = headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        return cookie.split(";")[0]

    def opened_link(self):
        for _ in range(500):
            if os.path.exists(self.opened):
                break
            time.sleep(0.01)
        with open(self.opened) as f:
            return f.read()

    def test_it_opens_the_browser_at_the_address_it_prints_on_this_machine_only(self):
        self.assertTrue(self.link.startswith(f"http://127.0.0.1:{self.port}{self.project}?code="), self.said)
        self.assertEqual(self.opened_link(), self.link)
        with self.assertRaises(ConnectionRefusedError):
            socket.create_connection(("127.0.0.2", self.port), timeout=5)

    def restart(self, **env):
        self.stop()
        self.process = subprocess.Popen([BINARY, "ui"], cwd=self.repo, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True, env={**self.env, **env})
        self.addCleanup(self.process.stderr.close)
        return re.search(r"http://\S+", self.process.stdout.readline()).group()

    def test_it_says_when_no_browser_opens(self):
        for browser in ("/no/such/browser", "/bin/false"):
            with self.subTest(browser):
                self.restart(BROWSER=browser)
                self.assertTrue(select.select([self.process.stderr], [], [], 10)[0], "nothing was said")
                self.assertIn("open the link above", self.process.stderr.readline())

    def test_an_empty_browser_setting_means_the_system_one(self):
        self.opened_link()
        folder = os.path.dirname(self.opened)
        system = os.path.join(folder, "open" if sys.platform == "darwin" else "xdg-open")
        os.rename(self.env["BROWSER"], system)
        os.remove(self.opened)
        link = self.restart(BROWSER="", PATH=f"{folder}:/usr/bin:/bin")
        self.assertEqual(self.opened_link(), link)

    def test_the_port_closes_when_the_command_stops(self):
        socket.create_connection(("127.0.0.1", self.port), timeout=5).close()
        self.stop()
        with self.assertRaises(ConnectionRefusedError):
            socket.create_connection(("127.0.0.1", self.port), timeout=5)

    def test_a_request_without_the_key_or_from_elsewhere_is_refused(self):
        cookie = self.key()
        name = cookie.split("=")[0]
        refused = {
            "no cookie": {},
            "wrong cookie": {"Cookie": f"{name}=0000"},
            "other origin": {"Cookie": cookie, "Origin": "http://example.com"},
            "other port's origin": {"Cookie": cookie, "Origin": "http://127.0.0.1:1"},
            "other host name": {"Cookie": cookie, "host": f"evil.example:{self.port}"},
        }
        for case, headers in refused.items():
            with self.subTest(case):
                self.assertEqual(self.get(self.project, **headers)[0], 403)
        self.assertEqual(self.get(f"{self.project}roadmap.json")[0], 403, "the data without a key")
        self.assertEqual(self.get(f"{self.project}?code={self.code}")[0], 403, "used code")
        self.assertEqual(self.get(self.project, method="POST", Cookie=cookie)[0], 405)
        own = f"http://127.0.0.1:{self.port}"
        served = 200 if BUILT else 503
        self.assertEqual(self.get(self.project, Cookie=cookie, Origin=own)[0], served)

    def test_a_fetch_the_browser_marks_as_from_another_page_is_refused(self):
        cookie = self.key()
        for site, status in (("same-site", 403), ("cross-site", 403), ("same-origin", None), ("none", None)):
            with self.subTest(site):
                got = self.get(self.project, **{"Cookie": cookie, "Sec-Fetch-Site": site})[0]
                self.assertEqual(got, status or (200 if BUILT else 503))

    def test_a_refused_body_that_never_arrives_neither_stops_nor_stalls_the_server(self):
        cookie = self.key()
        for length in (100_000, 9_999_999_999_999_999):
            with self.subTest(length):
                with socket.create_connection(("127.0.0.1", self.port), timeout=5) as held:
                    held.sendall(f"POST / HTTP/1.1\r\nHost: evil\r\nContent-Length: {length}\r\n\r\n".encode())
                    time.sleep(0.2)
                    self.assertEqual(self.get(self.project, Cookie=cookie)[0], 200 if BUILT else 503)

    def test_the_browser_runs_apart_so_ctrl_c_does_not_reach_it(self):
        self.opened_link()
        with open(self.opened + ".group") as f:
            self.assertNotEqual(int(f.read()), os.getpgid(self.process.pid))

    def connect(self, sent=b"", port=None):
        connection = socket.create_connection(("127.0.0.1", port or self.port), timeout=10)
        self.addCleanup(connection.close)
        connection.sendall(sent)
        return connection

    def answer(self, connection):
        said = b""
        try:
            while chunk := connection.recv(4096):
                said += chunk
        except ConnectionResetError:
            pass
        return said

    def serves_again(self, cookie):
        for _ in range(150):
            try:
                if self.get(self.project, Cookie=cookie)[0] == (200 if BUILT else 503):
                    return True
            except (OSError, http.client.HTTPException):
                pass
            time.sleep(0.1)
        return False

    def test_a_request_with_a_body_is_answered_and_closed(self):
        sent = f"POST / HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nContent-Length: 100000\r\n\r\n".encode()
        said = self.answer(self.connect(sent + b"x" * 1000))
        self.assertTrue(said.startswith(b"HTTP/1.1 405 "), said[:80])
        self.assertIn(b"Connection: close\r\n", said)

    def test_a_flood_of_requests_with_bodies_does_not_stop_it(self):
        self.restart_with_descriptors(256)
        cookie = self.key()
        for length in range(600):
            with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sender:
                try:
                    sender.sendall(f"POST / HTTP/1.1\r\nHost: evil\r\nContent-Length: {100_000 + length}\r\n\r\n".encode())
                except OSError:
                    pass
        time.sleep(2)
        self.assertIsNone(self.process.poll())
        self.assertTrue(self.serves_again(cookie))

    def test_a_connection_that_sends_no_whole_request_is_closed(self):
        idle, slow = self.connect(), self.connect(b"GET / HTTP/1.1\r\nX: ")
        started = time.monotonic()
        try:
            while time.monotonic() - started < 9:
                slow.sendall(b"x")
                time.sleep(0.5)
        except OSError:
            pass
        self.assertLess(time.monotonic() - started, 9, "a trickled request was never cut off")
        self.assertEqual(self.answer(idle), b"")

    def test_a_request_head_too_large_to_keep_is_refused(self):
        said = self.answer(self.connect(b"GET / HTTP/1.1\r\nX: " + b"x" * 40000))
        self.assertTrue(said.startswith(b"HTTP/1.1 431 "), said[:80])

    def test_idle_connections_past_what_it_can_hold_neither_stop_nor_stall_it(self):
        cookie = self.key()
        last = [self.connect() for _ in range(300)][-1]
        last.settimeout(2)
        self.assertEqual(self.answer(last), b"", "nothing limits how many it holds")
        self.assertTrue(self.serves_again(cookie))

    def restart_with_descriptors(self, descriptors):
        self.stop()

        def limit():
            resource.setrlimit(resource.RLIMIT_NOFILE, (descriptors, descriptors))

        self.process = subprocess.Popen([BINARY, "ui"], cwd=self.repo, stdout=subprocess.PIPE, text=True,
                                        preexec_fn=limit, env=self.env)
        url = urlsplit(re.search(r"http://\S+", self.process.stdout.readline()).group())
        self.port, self.code = url.port, url.query.removeprefix("code=")

    def test_running_out_of_descriptors_does_not_stop_it(self):
        self.restart_with_descriptors(32)
        cookie = self.key()
        for _ in range(80):
            self.connect()
        time.sleep(1)
        self.assertIsNone(self.process.poll())
        self.assertTrue(self.serves_again(cookie))

    def test_a_wrong_code_gets_no_key_and_does_not_spend_the_right_one(self):
        status, headers, _ = self.get(f"{self.project}?code=0000")
        self.assertEqual((status, "Set-Cookie" in headers), (403, False))
        self.key()

    def test_every_reply_says_the_page_runs_and_loads_only_its_own_things(self):
        cookie = self.key()
        replies = {
            "the page": self.get(self.project, Cookie=cookie),
            "its data": self.get(f"{self.project}runs.json", Cookie=cookie),
            "no such page": self.get("/nothing", Cookie=cookie),
            "refused": self.get(self.project),
        }
        for case, (_, headers, _) in replies.items():
            with self.subTest(case):
                policy = dict(part.split(" ", 1) for part in headers["Content-Security-Policy"].split("; "))
                self.assertEqual(policy, {
                    "default-src": "'none'", "script-src": "'self'", "style-src": "'self' 'unsafe-inline'",
                    "img-src": "'self'", "font-src": "'self'", "connect-src": "'self'",
                    "base-uri": "'none'", "form-action": "'none'", "frame-ancestors": "'none'"})

    def test_no_address_reaches_a_file(self):
        cookie = self.key()
        for path in ("/etc/passwd", "//etc/passwd", "/assets/../../Cargo.toml", f"{self.project}../../etc/passwd",
                     "/assets/%2e%2e%2f%2e%2e%2fetc%2fpasswd", "/p/../"):
            with self.subTest(path):
                status, _, body = self.get(path, Cookie=cookie)
                self.assertEqual(status, 404)
                self.assertNotIn("root:", body)

    def test_an_address_for_another_project_says_it_is_not_served_here(self):
        cookie = self.key()
        status, _, body = self.get("/p/%3Cother%3E/", Cookie=cookie)
        self.assertEqual(status, 404)
        self.assertIn("&lt;other&gt; is not served here", body)
        self.assertIn(f'href="{self.project}"', body)

    def test_the_current_project_shows_the_built_page_or_how_to_build_it(self):
        cookie = self.key()
        for path in (self.project, f"{self.project}components"):
            status, headers, body = self.get(path, Cookie=cookie)
            self.assertIn("text/html", headers["Content-Type"])
            if not BUILT:
                self.assertEqual(status, 503)
                self.assertIn("npm run build", body)
                continue
            self.assertEqual(status, 200)
            assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', body)
            self.assertTrue(assets)
            for asset in assets:
                status, headers, _ = self.get(asset, Cookie=cookie)
                self.assertEqual(status, 200, asset)
                self.assertIn("javascript" if asset.endswith(".js") else "css", headers["Content-Type"])


if __name__ == "__main__":
    unittest.main()
