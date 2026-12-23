"""Tests for the code index: code_index.py and its TypeScript extractor."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_ast import FixtureRepo
from test_status_flow import needs_node, run, typescript5

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CODE_INDEX = os.path.join(CORE, "skills", "ast", "scripts", "code_index.py")
SECONDS = 300
FIXTURES = os.path.join(CORE, "tests", "fixtures", "code-index")
TINY_FORMAT = os.path.join(CORE, "tests", "fixtures", "diagram", "call-tree", "packages", "tiny-format")


class IndexedRepo(unittest.TestCase):
    """A throwaway git repository holding one fixture, with TypeScript 5 installed and a temporary home."""

    fixture = "shop"
    shared = False

    @classmethod
    def setUpClass(cls):
        needs_node()
        cls.ts = typescript5()
        if cls.shared:
            cls.make_repo(cls)
            cls.addClassCleanup(cls.tmp.cleanup)

    def setUp(self):
        if not self.shared:
            self.make_repo(self)
            self.addCleanup(self.tmp.cleanup)

    @staticmethod
    def make_repo(target):
        target.tmp = tempfile.TemporaryDirectory()
        base = os.path.realpath(target.tmp.name)
        target.home = os.path.join(base, "home")
        target.root = os.path.join(base, "repo")
        os.makedirs(target.home)
        shutil.copytree(os.path.join(FIXTURES, target.fixture), target.root)
        with open(os.path.join(target.root, ".gitignore"), "w") as f:
            f.write("node_modules/\n")
        modules = os.path.join(target.root, "node_modules")
        shutil.copytree(TINY_FORMAT, os.path.join(modules, "tiny-format"))
        os.symlink(target.ts, os.path.join(modules, "typescript"))
        run("git", "init", "-q", target.root)

    def write(self, name, text):
        with open(os.path.join(self.root, name), "w", encoding="utf-8") as f:
            f.write(text)

    def index(self, *args, cwd=None):
        """Run code_index.py as the skill says: from inside the checkout, with no --repo."""
        return subprocess.run([sys.executable, CODE_INDEX, *args], capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=SECONDS, cwd=cwd or self.root,
                              env=dict(os.environ, HOME=self.home))

    def query(self, *args, cwd=None):
        r = self.index(*args, cwd=cwd)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def places(self, answer):
        return sorted((e["file"], e["line"]) for e in answer["results"])


class QueryTest(IndexedRepo):
    """Each of the five queries answers with file and line."""

    shared = True

    def test_definition_gives_the_file_and_line_it_is_declared_at(self):
        answer = self.query("definition", "priceOf")
        self.assertEqual(answer["status"], "found")
        self.assertEqual(self.places(answer), [("pricing.ts", 5)])

    def test_callers_finds_a_call_made_through_a_re_export(self):
        answer = self.query("callers", "priceOf")
        self.assertEqual(self.places(answer), [("orders.ts", 5)])
        self.assertEqual(answer["results"][0]["from"], "pricing.ts")

    def test_imports_lists_each_imported_name_with_its_file_or_package(self):
        answer = self.query("imports", "orders.ts")
        self.assertEqual(sorted((e["name"], e["line"], e["from"], e["package"]) for e in answer["results"]), [
            ("Item", 2, "index.ts", None), ("formatLine", 1, None, "tiny-format"), ("priceOf", 2, "index.ts", None)])

    def test_exports_lists_each_export_with_where_it_is_declared(self):
        answer = self.query("exports", "index.ts")
        self.assertEqual(sorted((e["name"], e["line"], e["symbol"], e["from"]) for e in answer["results"]), [
            ("Item", 2, "Item", "pricing.ts"), ("priceOf", 1, "priceOf", "pricing.ts")])

    def test_types_finds_each_use_of_a_type_across_files(self):
        answer = self.query("types", "Item")
        self.assertEqual(self.places(answer), [("orders.ts", 4), ("pricing.ts", 5)])


class AnswerTest(IndexedRepo):
    """Every answer says what it didn't find."""

    shared = True

    def test_a_missing_symbol_is_reported_as_not_found(self):
        answer = self.query("callers", "checkout")
        self.assertEqual((answer["status"], answer["results"]), ("not found", []))
        self.assertEqual(answer["notFound"], "no callers of checkout")

    def test_a_found_answer_has_nothing_not_found(self):
        self.assertIsNone(self.query("definition", "main")["notFound"])

    def test_a_file_outside_the_index_is_reported_as_not_in_the_index(self):
        self.assertEqual(self.query("imports", "pricing.ts")["notFound"], "no imports in pricing.ts")
        answer = self.query("imports", "README.md")
        self.assertEqual((answer["status"], answer["notFound"]), ("not found", "README.md is not in the index"))


class EditTest(IndexedRepo):
    """Answers after an edit: a new file's imports, and the refresh the first query reports."""

    def test_imports_includes_require_and_dynamic_import_in_a_javascript_file(self):
        self.write("legacy.js", 'const pricing = require("./pricing");\nconst fmt = require("tiny-format");\n'
                                'const name = "./orders";\nexport const later = () => import("./main");\n'
                                'export const skipped = () => import(name);\n')
        answer = self.query("imports", "legacy.js")
        self.assertEqual(sorted((e["name"], e["line"], e["from"], e["package"]) for e in answer["results"]), [
            ("*", 1, "pricing.ts", None), ("*", 2, None, "tiny-format"), ("*", 4, "main.ts", None)])

    def test_the_first_query_after_an_edit_reports_the_refresh(self):
        self.query("definition", "main")
        self.assertEqual(self.query("definition", "main")["refresh"], {"refreshed": False, "reparsed": [], "removed": []})
        self.write("main.ts", 'import { placeOrder } from "./orders";\n\nexport function main(): string {\n'
                              '  return placeOrder([{ name: "pen" }, { name: "ink" }]);\n}\n')
        self.assertEqual(self.query("definition", "main")["refresh"], {"refreshed": True, "reparsed": ["main.ts"], "removed": []})


class StoreTest(IndexedRepo):
    """One store per repository under ~/.claude, keyed on content hashes and shared by worktrees."""

    def test_a_second_worktree_reuses_the_store_and_reparses_nothing(self):
        run("git", "-C", self.root, "add", "-A")
        run("git", "-C", self.root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "fixture")
        other = os.path.join(os.path.dirname(self.root), "other")
        self.assertEqual(run("git", "-C", self.root, "worktree", "add", "-q", other).returncode, 0)
        first = self.query("definition", "priceOf")
        self.assertEqual(len(first["refresh"]["reparsed"]), 4)
        answer = self.query("definition", "priceOf", cwd=other)
        self.assertEqual(answer["refresh"], {"refreshed": False, "reparsed": [], "removed": []})
        self.assertEqual(self.places(answer), [("pricing.ts", 5)])
        stores = os.listdir(os.path.join(self.home, ".claude", "code-index"))
        self.assertEqual(len(stores), 1, stores)

    def test_only_the_changed_file_is_reparsed_when_its_exports_stay_the_same(self):
        self.query("definition", "priceOf")
        with open(os.path.join(self.root, "pricing.ts")) as f:
            text = f.read()
        self.write("pricing.ts", text.replace("Math.round(value)", "Math.floor(value)"))
        self.assertEqual(self.query("definition", "priceOf")["refresh"]["reparsed"], ["pricing.ts"])

    def test_a_deleted_file_is_dropped_from_the_index(self):
        self.query("definition", "main")
        os.remove(os.path.join(self.root, "main.ts"))
        answer = self.query("definition", "main")
        self.assertEqual((answer["status"], answer["refresh"]["removed"]), ("not found", ["main.ts"]))

    def test_a_new_file_resolves_an_import_written_before_it_existed(self):
        self.write("cart.ts", 'import { discount } from "./promo";\n\nexport const total = discount(10);\n')
        self.assertEqual(self.query("callers", "discount")["results"][0]["from"], None)
        self.write("promo.ts", "export function discount(n: number): number {\n  return n / 2;\n}\n")
        answer = self.query("callers", "discount")
        self.assertEqual([(e["file"], e["line"], e["symbol"], e["from"]) for e in answer["results"]],
                         [("cart.ts", 3, "discount", "promo.ts")])
        self.assertEqual(answer["refresh"]["reparsed"], ["cart.ts", "promo.ts"])

    def test_a_corrupt_store_is_rebuilt_from_scratch_with_a_note(self):
        self.query("definition", "main")
        folder = os.path.join(self.home, ".claude", "code-index")
        with open(os.path.join(folder, os.listdir(folder)[0]), "w") as f:
            f.write('{"files": {"main.ts": ')
        r = self.index("definition", "main")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(json.loads(r.stdout)["refresh"]["reparsed"]), 4)
        self.assertIn("code index: the store was unreadable, rebuilding it", r.stderr)

    def test_a_missing_node_exits_non_zero_with_one_line(self):
        bin_dir = os.path.join(self.home, "bin")
        os.makedirs(bin_dir)
        os.symlink(shutil.which("git"), os.path.join(bin_dir, "git"))
        r = subprocess.run([sys.executable, CODE_INDEX, "definition", "main"], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=SECONDS, cwd=self.root,
                           env=dict(os.environ, HOME=self.home, PATH=bin_dir))
        self.assertEqual(r.returncode, 3)
        self.assertEqual(r.stderr.strip().splitlines()[-1:], ["code_index.py: node is not installed or not on PATH"])
        self.assertNotIn("Traceback", r.stderr)

    def test_a_changed_tsconfig_reparses_every_file(self):
        self.query("definition", "main")
        self.write("tsconfig.json", '{"compilerOptions": {"target": "es2022", "module": "commonjs", "strict": false}}\n')
        self.assertEqual(len(self.query("definition", "main")["refresh"]["reparsed"]), 4)

    def test_renaming_an_export_reparses_importers_through_a_re_export(self):
        self.query("callers", "priceOf")
        with open(os.path.join(self.root, "pricing.ts")) as f:
            text = f.read()
        self.write("pricing.ts", text.replace("export function priceOf", "function costOf") + "\nexport { costOf as priceOf };\n")
        answer = self.query("callers", "costOf")
        self.assertEqual(self.places(answer), [("orders.ts", 5)])
        self.assertEqual(answer["refresh"]["reparsed"], ["index.ts", "orders.ts", "pricing.ts"])


class TsconfigTest(IndexedRepo):
    """Each file resolves its imports through its nearest tsconfig.json."""

    fixture = "two-projects"

    def test_each_project_resolves_the_others_alias_through_its_own_config(self):
        app = self.query("imports", "app/src/main.ts")["results"]
        lib = self.query("imports", "lib/src/label.ts")["results"]
        self.assertEqual([(e["name"], e["from"]) for e in app], [("label", "lib/src/label.ts")])
        self.assertEqual([(e["name"], e["from"]) for e in lib], [("currency", "app/src/config.ts")])


class PackageTest(IndexedRepo):
    """Calls into node_modules are recorded by package name only, and packages are never indexed."""

    def test_a_call_into_a_package_names_the_package_and_no_package_file_is_stored(self):
        os.remove(os.path.join(self.root, ".gitignore"))
        answer = self.query("callers", "formatLine")
        self.assertEqual([(e["file"], e["line"], e["from"], e["package"]) for e in answer["results"]],
                         [("orders.ts", 6, None, "tiny-format")])
        with open(os.path.join(self.home, ".claude", "code-index", os.listdir(os.path.join(self.home, ".claude", "code-index"))[0])) as f:
            self.assertNotIn("node_modules", f.read())


class ColdBuildTest(IndexedRepo):
    """The first query builds the whole index, with progress on stderr and JSON on stdout."""

    def test_a_cold_build_prints_progress_on_stderr_and_only_json_on_stdout(self):
        r = self.index("exports", "pricing.ts")
        self.assertEqual(r.returncode, 0, r.stderr)
        answer = json.loads(r.stdout)
        self.assertEqual(answer["refresh"]["reparsed"], ["index.ts", "main.ts", "orders.ts", "pricing.ts"])
        self.assertIn("code index: reparsing 4 of 4 typescript files", r.stderr)


class ShapeTest(IndexedRepo):
    """The stored entries take exactly the language-independent shape the reference documents."""

    def documented_shape(self):
        with open(os.path.join(CORE, "skills", "ast", "references", "code-index.md"), encoding="utf-8") as f:
            text = f.read()
        return json.loads(text.split("```json\n", 1)[1].split("```", 1)[0])

    def test_every_stored_entry_matches_the_documented_shape(self):
        shape = self.documented_shape()
        types = {"string": str, "integer": int, "null": type(None)}
        self.query("definition", "main")
        folder = os.path.join(self.home, ".claude", "code-index")
        with open(os.path.join(folder, os.listdir(folder)[0])) as f:
            entries = [e for record in json.load(f)["files"].values() for e in record["entries"]]
        self.assertEqual({e["kind"] for e in entries}, set(shape["kind"].split(" | ")))
        for entry in entries:
            self.assertEqual(set(entry), set(shape), entry)
            for key, allowed in shape.items():
                if key == "kind":
                    continue
                self.assertIsInstance(entry[key], tuple(types[t] for t in allowed.split(" | ")), (key, entry))


class LookupTest(unittest.TestCase):
    """The parser comes from the ast skill's lookup; with no single tool the command fails with its message."""

    def setUp(self):
        needs_node()
        self.repo = FixtureRepo("run")
        self.repo.setUp()
        os.makedirs(os.path.join(self.repo.root, "home"))
        with open(os.path.join(self.repo.root, "main.ts"), "w") as f:
            f.write("export const answer = 42;\n")

    def tearDown(self):
        self.repo.tearDown()

    def index(self):
        return subprocess.run([sys.executable, CODE_INDEX, "definition", "answer", "--repo", self.repo.root],
                              capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=SECONDS,
                              env=dict(os.environ, HOME=os.path.join(self.repo.root, "home")))

    def test_no_tool_exits_non_zero_with_the_lookups_message(self):
        r = self.index()
        self.assertEqual((r.returncode, r.stdout), (3, ""))
        self.assertIn("no typescript AST tool found", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_two_tools_exit_non_zero_with_the_lookups_message(self):
        self.repo.install("typescript")
        self.repo.install("ts-morph")
        r = self.index()
        self.assertEqual((r.returncode, r.stdout), (3, ""))
        self.assertIn("several typescript AST tools are installed", r.stderr)


if __name__ == "__main__":
    unittest.main()
