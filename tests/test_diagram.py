import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(CORE, "skills", "diagram")
SCRIPTS = os.path.join(SKILL, "scripts")
FIXTURES = os.path.join(CORE, "tests", "fixtures", "diagram")
SVG = ""


def run(*args):
    return subprocess.run(list(args), capture_output=True, text=True, stdin=subprocess.DEVNULL)


def fixture(name):
    return os.path.join(FIXTURES, name)


def needs_node():
    if not shutil.which("node"):
        raise unittest.SkipTest("node is not installed: the diagram scripts need Node")
    if not all(os.path.isdir(os.path.join(SKILL, "node_modules", p)) for p in ("elkjs", "typescript")):
        if not shutil.which("pnpm"):
            raise unittest.SkipTest("pnpm is not installed: can't install the diagram skill's packages")
        r = run("pnpm", "install", "--frozen-lockfile", "--dir", SKILL)
        if r.returncode:
            raise unittest.SkipTest("pnpm install failed in skills/diagram: " + r.stderr[-300:])


class NodeTest(unittest.TestCase):
    """Runs the diagram scripts, so skips with a reason when Node or pnpm is missing."""

    @classmethod
    def setUpClass(cls):
        needs_node()


def node(script, *args):
    return run("node", os.path.join(SCRIPTS, script), *args)


class RenderTest(NodeTest):
    """render.mjs draws a graph file as one self-contained HTML page."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = os.path.join(self.tmp.name, "diagram.html")

    def tearDown(self):
        self.tmp.cleanup()

    def render(self, name="all-marks.json"):
        r = node("render.mjs", fixture(name), self.out)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.out, encoding="utf-8") as f:
            return f.read()

    def test_page_has_inline_svg_and_nothing_external(self):
        html = self.render()
        self.assertIn("<svg", html)
        self.assertNotIn("<script", html.lower())
        self.assertNotIn("http", html.lower())
        svg = ET.fromstring(re.search(r"<svg.*</svg>", html, re.S).group(0))
        labels = {t.text for t in svg.iter(SVG + "text")}
        self.assertTrue({"Draft", "In review", "Published", "Archived", "Editing", "submit"} <= labels, labels)

    def test_each_mark_is_drawn_in_its_colour(self):
        svg = ET.fromstring(re.search(r"<svg.*</svg>", self.render(), re.S).group(0))
        colours = {"added": "#2e7d32", "removed": "#c62828", "unchanged": "#757575", "mismatch": "#ef8f00"}
        nodes = {g.get("data-id"): g.find("rect").get("stroke") for g in svg.iter("g") if g.get("class") == "node"}
        self.assertEqual(nodes, {"draft": colours["unchanged"], "review": colours["added"],
                                 "published": colours["mismatch"], "archived": colours["removed"]})
        edges = {(g.get("data-from"), g.get("data-to")): g.find("path").get("stroke")
                 for g in svg.iter("g") if g.get("class") == "edge"}
        self.assertEqual(edges, {("draft", "review"): colours["added"], ("review", "published"): colours["mismatch"],
                                 ("draft", "published"): colours["unchanged"],
                                 ("published", "archived"): colours["removed"]})

    def test_difference_list_names_every_marked_item(self):
        items = re.findall(r'<li data-mark="(\w+)"[^>]*>([^<]*)</li>', self.render())
        self.assertEqual(items, [
            ("added", "added node In review"),
            ("mismatch", "mismatch node Published"),
            ("removed", "removed node Archived"),
            ("added", "added edge Draft -&gt; In review (submit)"),
            ("mismatch", "mismatch edge In review -&gt; Published (approve)"),
            ("removed", "removed edge Published -&gt; Archived"),
        ])

    def test_labels_are_escaped(self):
        path = os.path.join(self.tmp.name, "symbols.json")
        with open(path, "w") as f:
            json.dump({"nodes": [{"id": "a", "label": "x < y & z"}]}, f)
        svg = ET.fromstring(re.search(r"<svg.*</svg>", self.render(path), re.S).group(0))
        self.assertIn("x < y & z", {t.text for t in svg.iter("text")})

    def test_graph_with_no_marks_lists_no_differences(self):
        unmarked = os.path.join(self.tmp.name, "unmarked.json")
        with open(unmarked, "w") as f:
            json.dump({"nodes": [{"id": "a"}, {"id": "b"}], "edges": [{"from": "a", "to": "b"}]}, f)
        html = self.render(unmarked)
        self.assertIn("No differences.", html)
        self.assertNotIn("<li", html)


class CompareTest(NodeTest):
    """compare.mjs checks a proof graph against its plan graph."""

    def compare(self, proof):
        return node("compare.mjs", fixture("plan.json"), fixture(proof))

    def test_identical_graphs_pass(self):
        r = self.compare("proof-identical.json")
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)

    def test_extra_edge_fails_and_is_named(self):
        r = self.compare("proof-extra-edge.json")
        self.assertEqual((r.returncode, r.stdout), (1, "extra edge Published -> Draft (withdraw)\n"), r.stderr)

    def test_missing_edge_fails_and_is_named(self):
        r = self.compare("proof-missing-edge.json")
        self.assertEqual((r.returncode, r.stdout), (1, "missing edge In review -> Published (approve)\n"), r.stderr)

    def code_compare(self, proof):
        return node("compare.mjs", fixture("code-plan.json"), fixture(proof))

    def test_code_graph_allows_an_unplanned_helper(self):
        r = self.code_compare("code-proof-helper.json")
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)

    def test_code_graph_fails_a_new_edge_between_planned_nodes(self):
        r = self.code_compare("code-proof-coupling.json")
        self.assertEqual((r.returncode, r.stdout), (1, "extra edge main -> save\n"), r.stderr)

    def test_code_graph_fails_a_missing_planned_node(self):
        r = self.code_compare("code-proof-missing.json")
        self.assertEqual(r.returncode, 1)
        self.assertIn("missing node run", r.stdout)

    def test_changed_edge_fails_and_is_named(self):
        r = self.compare("proof-changed-edge.json")
        self.assertEqual((r.returncode, r.stdout), (1, "changed edge Draft -> In review: label submit, now send\n"),
                         r.stderr)

    def code_compare_plan(self, plan, proof):
        return node("compare.mjs", fixture(plan), fixture(proof))

    def test_code_graph_ignores_node_labels(self):
        r = self.code_compare("code-proof-labels.json")
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)

    def test_code_graph_ignores_group_and_edge_labels(self):
        r = node("compare.mjs", fixture("code-plan-grouped.json"), fixture("code-proof-grouped.json"))
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)

    def test_non_code_graph_still_fails_a_changed_node_label(self):
        r = node("compare.mjs", fixture("plan.json"), fixture("status-proof-labels.json"))
        self.assertEqual((r.returncode, r.stdout), (1, "changed node Draft: label Draft, now Draft!\n"), r.stderr)

    def test_code_graph_passes_a_planned_edge_reached_through_a_helper(self):
        r = self.code_compare("code-proof-via-helper.json")
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)

    def test_code_graph_fails_a_planned_edge_reached_only_through_a_planned_node(self):
        r = self.code_compare("code-proof-via-planned.json")
        self.assertEqual(r.returncode, 1)
        self.assertIn("missing edge main -> run\n", r.stdout)

    def test_code_graph_fails_a_planned_edge_with_no_path(self):
        r = self.code_compare("code-proof-no-path.json")
        self.assertEqual((r.returncode, r.stdout), (1, "missing edge run -> save\n"), r.stderr)

    def test_code_graph_ignores_a_path_over_a_removed_edge(self):
        r = self.code_compare("code-proof-removed-path.json")
        self.assertEqual((r.returncode, r.stdout), (1, "missing edge run -> save\n"), r.stderr)

    def test_the_real_code_size_pair_passes(self):
        r = self.code_compare_plan("code-size-plan.json", "code-size-proof.json")
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)

    def test_code_graph_does_not_excuse_a_removed_planned_edge_through_a_helper(self):
        r = self.code_compare_plan("code-plan-removed-edge.json", "code-proof-removed-edge-via-helper.json")
        self.assertEqual((r.returncode, r.stdout), (1, "missing edge main -> run\n"), r.stderr)

    def test_code_graph_passes_a_planned_call_rerouted_through_a_new_helper(self):
        r = self.code_compare("code-proof-rerouted.json")
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)

    def test_code_graph_fails_a_planned_call_dropped_with_no_path(self):
        r = self.code_compare("code-proof-dropped.json")
        self.assertEqual((r.returncode, r.stdout), (1, "changed edge main -> run: mark unchanged, now removed\n"),
                         r.stderr)

    def test_code_graph_fails_an_added_planned_edge_reached_only_over_old_calls(self):
        r = self.code_compare_plan("code-plan-added-edge.json", "code-proof-added-via-old.json")
        self.assertEqual((r.returncode, r.stdout), (1, "missing edge main -> run\n"), r.stderr)

    def test_code_graph_passes_an_added_planned_edge_reached_over_a_new_call(self):
        r = self.code_compare_plan("code-plan-added-edge.json", "code-proof-added-via-new.json")
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)


class MergeTest(NodeTest):
    """merge.mjs writes one graph from a before and an after graph, marking what was added and removed."""

    def test_before_and_after_merge_with_added_and_removed_marked(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "plan.json")
            r = node("merge.mjs", fixture("run/current.json"), fixture("run/expected.json"), out)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(out) as f:
                merged = json.load(f)
        self.assertEqual(merged, {
            "title": "Calls from start in flow.ts",
            "groups": [{"id": "old", "label": "Old", "mark": "removed"}],
            "nodes": [
                {"id": "start", "label": "Start", "mark": "unchanged"},
                {"id": "check", "label": "Check", "mark": "added"},
                {"id": "finish", "label": "Finish", "mark": "unchanged"},
                {"id": "legacy", "label": "Legacy", "group": "old", "mark": "removed"},
            ],
            "edges": [
                {"from": "start", "to": "check", "label": "", "mark": "added"},
                {"from": "check", "to": "finish", "label": "", "mark": "added"},
                {"from": "start", "to": "finish", "label": "", "mark": "removed"},
                {"from": "finish", "to": "legacy", "label": "", "mark": "removed"},
            ],
        })

    def test_marks_in_the_inputs_are_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            before = os.path.join(d, "before.json")
            with open(before, "w") as f:
                json.dump({"nodes": [{"id": "a", "mark": "added"}]}, f)
            out = os.path.join(d, "merged.json")
            r = node("merge.mjs", before, before, out)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(out) as f:
                self.assertEqual(json.load(f)["nodes"], [{"id": "a", "label": "a", "mark": "unchanged"}])

    def test_merged_plan_and_proof_compare(self):
        with tempfile.TemporaryDirectory() as d:
            plan, match, miss = (os.path.join(d, n) for n in ("plan.json", "match.json", "miss.json"))
            for after, out in ((fixture("run/expected.json"), plan), (fixture("run/after-match.json"), match),
                               (fixture("run/after-mismatch.json"), miss)):
                self.assertEqual(node("merge.mjs", fixture("run/current.json"), after, out).returncode, 0)
            self.assertEqual(node("compare.mjs", plan, match).returncode, 0)
            r = node("compare.mjs", plan, miss)
        self.assertEqual((r.returncode, r.stdout), (1, "changed edge Start -> Finish: mark removed, now unchanged\n"))


class MermaidTest(NodeTest):
    """mermaid.mjs writes a graph as a Mermaid block for a pull request body."""

    def test_fixture_matches_its_snapshot(self):
        r = node("mermaid.mjs", fixture("all-marks.json"))
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(fixture("all-marks.mermaid.md"), encoding="utf-8") as f:
            self.assertEqual(r.stdout, f.read())

    def test_quotes_in_labels_are_escaped(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "quoted.json")
            with open(path, "w") as f:
                json.dump({"nodes": [{"id": "a", "label": 'Say "hi"'}]}, f)
            r = node("mermaid.mjs", path)
        self.assertIn('n0["Say #quot;hi#quot;"]', r.stdout)


class GraphFileTest(NodeTest):
    """Every script refuses a graph file that doesn't hold together."""

    def check(self, graph):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "bad.json")
            with open(path, "w") as f:
                json.dump(graph, f)
            return node("mermaid.mjs", path)

    def test_edge_to_an_unknown_node_is_refused(self):
        r = self.check({"nodes": [{"id": "a"}], "edges": [{"from": "a", "to": "ghost"}]})
        self.assertEqual(r.returncode, 2)
        self.assertIn("edge a -> ghost names an unknown node", r.stderr)

    def test_unknown_mark_is_refused(self):
        r = self.check({"nodes": [{"id": "a", "mark": "moved"}]})
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown mark moved", r.stderr)


class TypesTest(NodeTest):
    """Every diagram script passes TypeScript's strict check of its JSDoc types."""

    def test_the_scripts_type_check(self):
        r = run("pnpm", "--dir", SKILL, "exec", "tsc", "-p", SKILL)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class PackageTest(unittest.TestCase):
    """The skill installs with pnpm; elkjs is its only runtime dependency and the type checker is dev-only."""

    def test_elkjs_is_the_only_dependency_and_pnpm_locks_it(self):
        with open(os.path.join(SKILL, "package.json")) as f:
            package = json.load(f)
        self.assertEqual(list(package.get("dependencies", {})), ["elkjs"])
        self.assertEqual(sorted(package.get("devDependencies", {})), ["@types/node", "typescript"])
        with open(os.path.join(SKILL, "SKILL.md")) as f:
            self.assertIn("pnpm install --prod --dir", f.read())
        with open(os.path.join(SKILL, "pnpm-lock.yaml")) as f:
            self.assertIn("elkjs", f.read())
        for other in ("package-lock.json", "yarn.lock"):
            self.assertFalse(os.path.exists(os.path.join(SKILL, other)), other)


class PythonCliTest(unittest.TestCase):
    def extract(self, *args):
        with tempfile.TemporaryDirectory() as home:
            skills = os.path.join(home, ".claude", "skills")
            os.makedirs(skills)
            installed = os.path.join(skills, "diagram")
            os.symlink(SKILL, installed)
            return run("python3", os.path.join(installed, "kinds/python-cli/scripts/extract.py"), *args)

    def test_dispatch(self):
        result = self.extract(fixture("python-cli/example.py"))
        self.assertEqual(result.returncode, 0, result.stderr)
        graph = json.loads(result.stdout)
        self.assertEqual(graph["nodes"][0], {"id": "main", "label": "example.py"})
        self.assertEqual({e["to"] for e in graph["edges"] if e["from"] == "main"},
                         {"initialize", "update"})
        self.assertNotIn("unused", [node["id"] for node in graph["nodes"]])

    def test_operations(self):
        result = self.extract(fixture("python-cli/example.py"), "--label", "read=Read source")
        self.assertEqual(result.returncode, 0, result.stderr)
        graph = json.loads(result.stdout)
        self.assertIn({"id": "read", "label": "Read source"}, graph["nodes"])
        self.assertCountEqual([(e["from"], e["to"]) for e in graph["edges"]],
                              [("main", "initialize"), ("main", "update"),
                               ("update", "function:write"), ("function:write", "read"), ("function:write", "write"),
                               ("initialize", "create"), ("initialize", "write"), ("update", "read"), ("update", "write")])

    def test_path_open_operations(self):
        result = self.extract(fixture("python-cli/path_open.py"))
        self.assertEqual(result.returncode, 0, result.stderr)
        graph = json.loads(result.stdout)
        self.assertCountEqual([(e["from"], e["to"]) for e in graph["edges"]],
                              [("main", "create"), ("main", "read"), ("main", "write")])

    def test_open_modes_by_letter_and_only_on_path_receivers(self):
        result = self.extract(fixture("python-cli/open_modes.py"))
        self.assertEqual(result.returncode, 0, result.stderr)
        graph = json.loads(result.stdout)
        self.assertCountEqual([(e["from"], e["to"]) for e in graph["edges"] if e["from"] != "main"],
                              [("binary", "read"), ("append", "write"), ("both", "write"), ("both", "read"),
                               ("text", "write"), ("keyword", "write"), ("exclusive", "create"),
                               ("exclusive", "read")])

    def test_label_without_equals_is_refused(self):
        result = self.extract(fixture("python-cli/example.py"), "--label", "foo")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("--label foo: expected ID=TEXT", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_invalid_input(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "input.py")
            for source, message in [(None, "input.py"), ("def", "syntax"), ("", "main")]:
                if source is not None:
                    with open(path, "w") as f:
                        f.write(source)
                result = self.extract(path)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(message, result.stderr.lower())
                self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
