"""Tests for `jig ui`: where it listens, what it refuses, and what it serves."""
import http.client
import os
import re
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
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = os.path.join(tmp.name, PROJECT)
        os.makedirs(os.path.join(repo, ".git"))
        self.opened = os.path.join(tmp.name, "opened")
        browser = os.path.join(tmp.name, "browser")
        with open(browser, "w") as f:
            f.write(f'#!/bin/sh\nprintf %s "$1" > "{self.opened}.new" && mv "{self.opened}.new" "{self.opened}"\n')
        os.chmod(browser, 0o755)
        self.process = subprocess.Popen([BINARY, "ui"], cwd=repo, stdout=subprocess.PIPE, text=True,
                                        env={"PATH": "/usr/bin:/bin", "HOME": tmp.name, "BROWSER": browser})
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
        self.assertEqual((status, headers["Location"]), (303, self.project))
        cookie = headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        return cookie.split(";")[0]

    def test_it_opens_the_browser_at_the_address_it_prints_on_this_machine_only(self):
        self.assertTrue(self.link.startswith(f"http://127.0.0.1:{self.port}{self.project}?code="), self.said)
        for _ in range(500):
            if os.path.exists(self.opened):
                break
            time.sleep(0.01)
        with open(self.opened) as f:
            self.assertEqual(f.read(), self.link)
        with self.assertRaises(ConnectionRefusedError):
            socket.create_connection(("127.0.0.2", self.port), timeout=5)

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
        self.assertEqual(self.get(f"{self.project}?code={self.code}")[0], 403, "used code")
        self.assertEqual(self.get(self.project, method="POST", Cookie=cookie)[0], 405)
        own = f"http://127.0.0.1:{self.port}"
        self.assertNotIn(self.get(self.project, Cookie=cookie, Origin=own)[0], (403, 404))

    def test_a_wrong_code_gets_no_key_and_does_not_spend_the_right_one(self):
        status, headers, _ = self.get(f"{self.project}?code=0000")
        self.assertEqual((status, "Set-Cookie" in headers), (403, False))
        self.key()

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
