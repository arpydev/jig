"""The user guide's claims, checked against the repository: its anchors, every link into it, its Commands and
skills tables, the settings example, and the install and uninstall dry runs it tells a reader to start with."""
import glob
import os
import re
import subprocess
import sys
import tempfile
import unittest

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUIDE = os.path.join(CORE, "docs", "guide.md")
SETTINGS = os.path.join(CORE, "skills", "setup-workflow", "scripts", "settings.py")
KNOWN_ANCHORS = ["aims", "credits", "the-loop", "adding-a-skill", "install", "check-the-guards", "update",
                 "set-up-a-repository", "step-additions", "the-core-skills-today", "grading-and-autonomy", "packs"]
ENTRY_POINTS = ["install.sh", "update.sh", "uninstall.sh", "scripts/doctor.py", "settings.py check",
                "upgrade.py"]
UNRELEASED = ["#73", "#77", "#79", "#80", "#82", "#69"]
LINK = re.compile(r"(?:docs/)?guide\.md#([\w-]+)|/guide/#([\w-]+)")
SKIP_SUFFIXES = (".lock", ".png", ".ico", ".svg", ".woff2")


def slug(heading, seen):
    """GitHub's heading id: lowercase, punctuation dropped, spaces to hyphens, repeats numbered."""
    base = re.sub(r"[^\w\- ]", "", heading.strip().lower().replace("`", "")).replace(" ", "-")
    n = seen.get(base, 0)
    seen[base] = n + 1
    return base if n == 0 else f"{base}-{n}"


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def guide_text():
    return read(GUIDE)


def headings(text):
    seen, out, fenced = {}, [], False
    for line in text.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        m = None if fenced else re.match(r"#{1,6} (.+)", line)
        if m:
            out.append((m.group(1), slug(m.group(1), seen)))
    return out


def anchors(text):
    return {a for _, a in headings(text)}


def section(text, title):
    """The text under a `## title` heading, up to the next `## ` heading."""
    m = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    return m.group(1) if m else ""


def tracked_files():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=CORE, capture_output=True, text=True, check=True).stdout
    return [p for p in out.split("\0") if p and not p.endswith(SKIP_SUFFIXES) and "package-lock" not in p
            and "/upstream/" not in p and p != "tests/test_guide.py"]


def skill_folders():
    root = os.path.join(CORE, "skills")
    return sorted(n for n in os.listdir(root) if os.path.exists(os.path.join(root, n, "SKILL.md")))


class Anchors(unittest.TestCase):
    def test_every_known_anchor_still_exists(self):
        missing = [a for a in KNOWN_ANCHORS if a not in anchors(guide_text())]
        self.assertEqual(missing, [], "guide.md lost an anchor that other pages link to")

    def test_every_link_into_the_guide_resolves(self):
        have, broken = anchors(guide_text()), []
        for path in tracked_files():
            try:
                text = read(os.path.join(CORE, path))
            except (UnicodeDecodeError, FileNotFoundError):
                continue
            for m in LINK.finditer(text):
                a = m.group(1) or m.group(2)
                if a not in have:
                    broken.append(f"{path}: #{a}")
        self.assertEqual(broken, [], "links to guide sections that do not exist")

    def test_every_place_an_agent_starts_from_links_the_upgrade_walkthrough(self):
        starts = ["README.md", "AGENTS.md", "CLAUDE.md", "scripts/upgrade.py"]
        missing = [p for p in starts if "docs/guide.md#upgrade-from-v190" not in read(os.path.join(CORE, p))]
        self.assertEqual(missing, [])
        self.assertIn("(#upgrade-from-v190)", section(guide_text(), "Start here"))

    def test_the_upgrade_walkthrough_covers_each_stop_and_what_the_script_cannot_see(self):
        text = guide_text().split("### Upgrade from v1.9.0\n")[1].split("\n### ")[0]
        rows = [r.split("|")[1:3] for r in text.splitlines() if r.startswith("| ")]
        for stop, fix in (("guards fail their check", "disableAllHooks"), ("install is incomplete", "install.sh"),
                          ("run is not finished", "move the file"), ("settings.json", "Fix it"),
                          ("saved plan is damaged", "checkout v1.9.0")):
            matching = [does for says, does in rows if stop in says]
            self.assertEqual(len(matching), 1, stop)
            self.assertIn(fix, matching[0], stop)
        self.assertRegex(text, r"`runData`[^\n]*outside `~/\.jig/runs`")
        self.assertRegex(text, r"part-way[^\n]*going back[^\n]*run")
        self.assertRegex(text, r"checkout main[^\n]*update\.sh")

    def test_both_lists_of_what_jig_does_have_merges(self):
        lists = [line for line in guide_text().splitlines() if "`implement` and `implement-spec` skills" in line]
        self.assertEqual(len(lists), 2)
        self.assertEqual([line for line in lists if not re.search(r"\bmerges\b", line)], [])

    def test_every_in_page_link_resolves(self):
        text = guide_text()
        have = anchors(text)
        broken = [a for a in re.findall(r"\]\(#([\w-]+)\)", text) if a not in have]
        self.assertEqual(broken, [])

    def test_the_unreleased_section_has_one_entry_per_issue(self):
        body = section(guide_text(), "Jig 2.0 (unreleased)")
        self.assertTrue(body, "no 'Jig 2.0 (unreleased)' section")
        missing = [i for i in UNRELEASED if len(re.findall(rf"{i}\b", body)) != 1]
        self.assertEqual(missing, [], "each issue appears once in the unreleased section")


class Tables(unittest.TestCase):
    def test_commands_table_has_a_row_per_entry_point_linking_its_section(self):
        body = section(guide_text(), "Commands")
        have = anchors(guide_text())
        rows = [r for r in body.splitlines() if r.startswith("| `")]
        for entry in ENTRY_POINTS:
            row = next((r for r in rows if entry in r.split("|")[1]), None)
            self.assertIsNotNone(row, f"no Commands row for {entry}")
            link = re.search(r"\]\(#([\w-]+)\)", row)
            self.assertTrue(link and link.group(1) in have, f"the {entry} row must link a section of the guide")

    def test_every_non_bench_jig_command_is_in_the_commands_table_or_the_unreleased_section(self):
        source = "".join(read(p) for p in glob.glob(os.path.join(CORE, "src", "**", "*.rs"), recursive=True))
        names = re.findall(r'pub const \w+: Command = Command \{\s*name: "([a-z-]+)"', source)
        self.assertIn("status", names)
        body = section(guide_text(), "Commands") + section(guide_text(), "Jig 2.0 (unreleased)")
        missing = [n for n in names if not n.startswith("bench-") and f"jig {n}" not in body]
        self.assertEqual(missing, [], "jig commands the guide doesn't mention")

    def test_skills_table_has_a_row_per_skill(self):
        body = section(guide_text(), "The core skills today")
        cells = " ".join(r.split("|")[1] for r in body.splitlines() if r.startswith("| `"))
        missing = [s for s in skill_folders() if f"`{s}`" not in cells]
        self.assertEqual(missing, [], "skills with no row in the guide's skills table")


class Examples(unittest.TestCase):
    def test_the_settings_example_passes_the_settings_check(self):
        text = section(guide_text(), "Set up a repository")
        block = next(b for b in re.findall(r"```json\n(.*?)```", text, re.S) if '"version"' in b)
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            subprocess.run(["git", "init", "-q", root], check=True)
            os.makedirs(os.path.join(root, ".claude"))
            with open(os.path.join(root, ".claude", "workflow.json"), "w") as f:
                f.write(block)
            r = subprocess.run([sys.executable, SETTINGS, "check", "--repo", root], capture_output=True, text=True,
                               env=dict(os.environ, CLAUDE_HOME=os.path.join(root, "home")))
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), r.stdout + r.stderr)

    def run_scripts(self, *commands):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, CLAUDE_HOME=os.path.join(tmp, "home"), HOME=tmp)
            for script, *args in commands:
                r = subprocess.run([os.path.join(CORE, script), *args], capture_output=True, text=True, env=env)
                self.assertEqual(r.returncode, 0, script + r.stdout + r.stderr)
            return r.stdout

    def test_the_install_dry_run_lists_links_on_a_fresh_home(self):
        self.assertRegex(self.run_scripts(["install.sh", "--dry-run"]), r"would link \S+/skills/implement ")

    def test_the_uninstall_dry_run_lists_what_an_install_added(self):
        out = self.run_scripts(["install.sh", "--owner", "no"], ["uninstall.sh", "--dry-run"])
        self.assertRegex(out, r"would remove \S+/skills/implement\n")

    def test_the_fixture_pack_installs_in_a_dry_run(self):
        out = self.run_scripts(["install.sh", "--dry-run", "--pack", os.path.join(CORE, "tests", "fixtures", "pack")])
        for added in ("skills/fixture-skill ", "agents/fixture-agent.md ", "hooks/fixture-guard.py "):
            self.assertRegex(out, rf"would link \S+/{re.escape(added)}")
        self.assertIn("project   fixture-project", out)


class FailurePointers(unittest.TestCase):
    def run_failure(self, *cmd):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, CLAUDE_HOME=os.path.join(tmp, "home"), HOME=tmp)
            subprocess.run(["git", "init", "-q", tmp], check=True)
            return subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=tmp)

    def test_each_command_points_at_the_guide_when_it_fails(self):
        doctor = os.path.join(CORE, "scripts", "doctor.py")
        failures = {
            "install.sh": [os.path.join(CORE, "install.sh"), "--bogus"],
            "update.sh": [os.path.join(CORE, "update.sh"), "--bogus"],
            "uninstall.sh": [os.path.join(CORE, "uninstall.sh"), "--bogus"],
            "doctor.py": [sys.executable, doctor, "--bogus"],
            "upgrade.py": [sys.executable, os.path.join(CORE, "scripts", "upgrade.py"), "preview"],
            "settings.py check": [sys.executable, SETTINGS, "check", "--repo", "."],
        }
        for name, cmd in failures.items():
            r = self.run_failure(*cmd)
            self.assertNotEqual(r.returncode, 0, name)
            self.assertRegex(r.stdout + r.stderr, r"docs/guide\.md#[\w-]+", f"{name} prints no guide pointer")

    def test_unreadable_json_points_at_the_guide(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            subprocess.run(["git", "init", "-q", root], check=True)
            os.makedirs(os.path.join(root, ".claude"))
            for name in (os.path.join(".claude", "workflow.json"), "settings.json"):
                with open(os.path.join(root, name), "w") as f:
                    f.write("{")
            for cmd in ([SETTINGS, "check", "--repo", root], [os.path.join(CORE, "scripts", "doctor.py"), "--home", root]):
                r = subprocess.run([sys.executable, *cmd], capture_output=True, text=True)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertRegex(r.stdout + r.stderr, r"docs/guide\.md#[\w-]+", f"{cmd[0]} prints no guide pointer")


if __name__ == "__main__":
    unittest.main()
