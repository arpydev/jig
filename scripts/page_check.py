#!/usr/bin/env python3
"""Check the `jig ui` page in a real browser: accessibility with axe, and a screenshot to look at, for each page in
both themes, narrow and wide.

Usage (from any repository `jig ui` can serve):
  page_check.py [--shots FOLDER] [--jig PROGRAM] [PAGE ...]

It builds the page and `jig` first, unless --jig names a built one. Every page the page's own navigation links to is
checked; name any other as it follows the project in the address, such as `components`. Screenshots go to
target/page-check unless --shots says otherwise. It exits 1 when a page breaks a rule or can't be checked.

It uses an installed Chrome, Chromium or Edge, on Windows too when run in WSL. PAGE_CHECK_BROWSER names another.
Standard library only; axe comes from ui/node_modules.
"""
import argparse
import contextlib
import html
import http.client
import http.server
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs, quote, urlencode, urlsplit

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI = os.path.join(CORE, "ui")
AXE = os.path.join(UI, "node_modules", "axe-core", "axe.min.js")
THEMES = ("light", "dark")
SESSIONS = ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID")
WIDTHS = (1280, 390)
HEIGHT = 800
NAMES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge")
INSTALLED = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/mnt/c/Program Files/Google/Chrome/Application/chrome.exe",
    "/mnt/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
)
NEEDS = "Install Chrome, Chromium or Edge, or set PAGE_CHECK_BROWSER to the path of one."
CHECK = """<!doctype html><title>page check</title><style>body{margin:0;overflow:hidden}iframe{border:0;display:block}</style>
<iframe title="page" width="%(width)s" height="%(height)s"></iframe><pre id="result" hidden></pre><script>
const { page, theme } = Object.fromEntries(new URLSearchParams(location.search));
localStorage.setItem('mantine-color-scheme-value', theme);
const frame = document.querySelector('iframe');
const settled = (root) => new Promise((resolve) => {
  let timer = setTimeout(resolve, 1000);
  new MutationObserver(() => { clearTimeout(timer); timer = setTimeout(resolve, 1000); })
    .observe(root, { subtree: true, childList: true, attributes: true, characterData: true });
});
const check = async () => {
  const shown = frame.contentDocument;
  await settled(shown.documentElement);
  const axe = shown.createElement('script');
  axe.src = '/axe.js';
  await new Promise((resolve) => { axe.onload = resolve; shown.head.append(axe); });
  const { violations } = await frame.contentWindow.axe.run(shown);
  document.getElementById('result').textContent = JSON.stringify({
    theme: shown.documentElement.dataset.mantineColorScheme ?? 'unknown',
    height: shown.documentElement.scrollHeight,
    pages: [...shown.querySelectorAll('nav[aria-label="Pages"] a')].map((link) => link.pathname),
    violations: violations.flatMap(({ id, impact, nodes }) =>
      nodes.map(({ target }) => `${id} (${impact}): ${target.join(' ')}`)),
  });
};
frame.addEventListener('load', check);
frame.src = page;
</script>"""


def find_browser():
    named = os.environ.get("PAGE_CHECK_BROWSER")
    if named:
        return shutil.which(named) or sys.exit(f"No browser at {named}. {NEEDS}")
    found = next(filter(None, map(shutil.which, (*NAMES, *INSTALLED))), None)
    return found or sys.exit(f"No browser found. {NEEDS}")


def build():
    if not os.path.isfile(AXE):
        subprocess.run(["npm", "--prefix", UI, "ci", "--loglevel=error"], check=True)
    subprocess.run(["npm", "--prefix", UI, "run", "build", "--silent"], check=True)
    subprocess.run(["cargo", "build", "-q", "--manifest-path", os.path.join(CORE, "Cargo.toml")], check=True)
    return os.path.join(CORE, "target", "debug", "jig")


@contextlib.contextmanager
def served(jig):
    """The host, home page and key cookie of a running `jig ui`."""
    env = {name: value for name, value in os.environ.items() if name not in SESSIONS}
    with subprocess.Popen([jig, "ui"], stdout=subprocess.PIPE, text=True, env={**env, "BROWSER": "true"}) as ui:
        try:
            link = re.search(r"http://\S+", ui.stdout.readline())
            if not link:
                sys.exit("`jig ui` didn't start.")
            url = urlsplit(link.group())
            _, headers, _ = fetch(url.netloc, f"{url.path}?{url.query}")
            yield url.netloc, url.path, headers["Set-Cookie"].split(";")[0]
        finally:
            ui.terminate()


def fetch(host, path, **headers):
    connection = http.client.HTTPConnection(host, timeout=60)
    with contextlib.closing(connection):
        connection.request("GET", path, headers=headers)
        reply = connection.getresponse()
        return reply.status, reply.headers, reply.read()


@contextlib.contextmanager
def relay(host, cookie):
    """The check's address, and what didn't load through it. It passes requests on to `jig ui` with its key, and adds
    the check and axe beside its pages. Only a browser that opened the check, with this run's own key, is answered."""
    key, lost = secrets.token_hex(16), {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlsplit(self.path)
            asked = parse_qs(url.query)
            opened = url.path == "/page-check" and asked.get("key") == [key]
            if not opened and f"page-check={key}" not in self.headers.get("Cookie", "").split("; "):
                self.answer(403, "text/plain", b"Not this check's browser.")
            elif opened:
                size = {name: int(asked[name][0]) for name in ("width", "height")}
                self.answer(200, "text/html; charset=utf-8", (CHECK % size).encode(),
                            ("Set-Cookie", f"page-check={key}; Path=/; HttpOnly; SameSite=Strict"))
            elif url.path == "/axe.js":
                with open(AXE, "rb") as f:
                    self.answer(200, "text/javascript; charset=utf-8", f.read())
            else:
                status, headers, body = fetch(host, self.path, Cookie=cookie)
                if status >= 400 and url.path != "/favicon.ico":
                    lost[self.path] = f"{status} {body.decode('utf-8', 'replace').strip()}"
                policy = headers["Content-Security-Policy"].replace("frame-ancestors 'none'", "frame-ancestors 'self'")
                self.answer(status, headers["Content-Type"], body, ("Content-Security-Policy", policy))

        def answer(self, status, kind, body, *headers):
            self.send_response(status)
            for header in headers:
                self.send_header(*header)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/page-check?key={key}", lost
        finally:
            server.shutdown()


def said(*command, **options):
    return subprocess.run(command, capture_output=True, text=True, check=True, **options).stdout.strip()


def profiles(program):
    """Where a browser's profile can go: one on Windows can't lock files on the WSL disk."""
    if program.endswith(".exe"):
        return said("wslpath", "-u", said("cmd.exe", "/c", "echo %TEMP%", cwd="/mnt/c"))
    return None


class Browser:
    def __init__(self, program, profile):
        self.program, self.profile = program, profile

    def path(self, path):
        return said("wslpath", "-w", path) if self.program.endswith(".exe") else path

    def run(self, url, width, height, *flags):
        done = subprocess.run(
            [self.program, "--headless=new", "--disable-gpu", "--no-first-run", "--hide-scrollbars",
             f"--user-data-dir={self.path(self.profile)}", f"--window-size={width},{height}",
             "--virtual-time-budget=30000", *flags, url],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=120, check=False)
        return done.stdout.decode("utf-8", "replace")

    def result(self, url, width):
        """What the check found. Windows can take a moment to reach a port just opened in WSL, so it asks again."""
        for _ in range(10 if self.program.endswith(".exe") else 1):
            if found := self.dumped(url, width):
                return found
            time.sleep(0.5)
        return None

    def dumped(self, url, width):
        dumped = re.search(r'<pre id="result"[^>]*>(\{.*?\})</pre>', self.run(url, width, HEIGHT, "--dump-dom"), re.S)
        return json.loads(html.unescape(dumped.group(1))) if dumped else None

    def draw(self, url, width, height, file):
        open(file, "w").close()
        self.run(url, width, height, f"--screenshot={self.path(file)}")
        if not os.path.getsize(file):
            sys.exit(f"{self.program} drew nothing in {file}")


def check_page(browser, address, page, name, shots):
    """What is wrong with a page in each theme and width, and the pages it links to."""
    wrong, linked = [], []
    for theme in THEMES:
        for width in WIDTHS:
            shown = f"{name}-{theme}-{width}"

            def url(height, theme=theme, width=width):
                asked = {"page": page, "theme": theme, "width": width, "height": height}
                return f"{address}&{urlencode(asked)}"

            found = browser.result(url(HEIGHT), width)
            if not found:
                sys.exit(f"{shown}: {browser.program} gave no result")
            if found["theme"] != theme:
                wrong.append(f"{shown}: shown in the {found['theme']} theme")
            wrong += [f"{shown}: {violation}" for violation in found["violations"]]
            linked = found["pages"]
            browser.draw(url(found["height"]), width, found["height"], os.path.join(shots, f"{shown}.png"))
    return wrong, linked


def check(browser, address, home, named, shots):
    waiting = [home, *(home + quote(page.strip("/")) for page in named)]
    seen, wrong = [], []
    while waiting:
        page = waiting.pop(0)
        if page in seen:
            continue
        seen.append(page)
        name = page.removeprefix(home).replace("/", "-") or "home"
        found, linked = check_page(browser, address, page, name, shots)
        wrong += found
        waiting += linked
    return seen, wrong


def main(args):
    parser = argparse.ArgumentParser(description="Check the `jig ui` page in a real browser.")
    parser.add_argument("--jig", help="a built `jig`, instead of building this checkout's")
    parser.add_argument("--shots", default=os.path.join(CORE, "target", "page-check"), help="where screenshots go")
    parser.add_argument("pages", nargs="*", metavar="PAGE", help="a page the navigation doesn't link to")
    asked = parser.parse_args(args)
    program = find_browser()
    jig = asked.jig or build()
    shots = os.path.abspath(asked.shots)
    os.makedirs(shots, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=profiles(program), ignore_cleanup_errors=True) as profile, \
            served(jig) as (host, home, cookie), relay(host, cookie) as (address, lost):
        seen, wrong = check(Browser(program, profile), address, home, asked.pages, shots)
    wrong += [f"{path}: {why}" for path, why in lost.items()]
    print("\n".join([*wrong, f"{len(seen)} pages checked, {len(wrong)} problems. Screenshots: {shots}"]))
    return 1 if wrong else 0


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("Stopped."))
    sys.exit(main(sys.argv[1:]))
