import json
import os
import shutil
import unittest

from test_call_tree import COMPARE, EXTRACT, FIXTURES, FixtureProject, edges
from test_diagram import SCRIPTS
from test_status_flow import read_json, run


class ReactProject(FixtureProject):
    """The call-tree project with a React page in two files and the tiny-ui package."""

    def setUp(self):
        super().setUp()
        shutil.copytree(os.path.join(FIXTURES, "react", "page"), self.root, dirs_exist_ok=True)
        shutil.copytree(os.path.join(FIXTURES, "packages", "tiny-ui"), os.path.join(self.root, "node_modules", "tiny-ui"))


class ComponentTest(ReactProject):
    """extract.mjs follows the components a React component renders."""

    def test_rendered_components_are_followed_across_files(self):
        own = {(a, b) for a, b in edges(self.graph("Page", file="Page.tsx")) if not b.startswith("tiny-ui")}
        self.assertEqual(own, {("Page.tsx#Page", "parts.tsx#Row"), ("Page.tsx#Page", "parts.tsx#Details"),
                               ("parts.tsx#Details", "parts.tsx#Row"), ("parts.tsx#Row", "parts.tsx#shorten")})

    def test_a_package_component_is_an_end_point_under_its_own_name(self):
        graph = self.graph("Page", file="Page.tsx")
        package = {(a, b) for a, b in edges(graph) if "tiny-ui" in a + b}
        self.assertEqual(package, {("Page.tsx#Page", "tiny-ui#Card"), ("Page.tsx#Page", "tiny-ui#Card.Section"),
                                   ("parts.tsx#Row", "tiny-ui#Text")})
        self.assertEqual({n["group"] for n in graph["nodes"] if n["id"].startswith("tiny-ui")}, {"tiny-ui"})

    def test_a_component_from_a_prop_or_picked_at_run_time_is_left_out(self):
        labels = {n["label"] for n in self.graph("Page", file="Page.tsx")["nodes"]}
        self.assertEqual(labels, {"Page", "Row", "Details", "shorten", "Card", "Card.Section", "Text"})

    def test_a_class_component_is_followed_through_its_render_method(self):
        self.write("Old.tsx", 'import { Row } from "./parts";\n'
                              "class Old { render() { return <Row name=\"old\" />; } }\n"
                              "export const Start = () => <Old />;\n")
        self.assertIn(("Old.tsx#Old.render", "parts.tsx#Row"), edges(self.graph("Start", file="Old.tsx")))

    def test_a_default_export_without_a_name_is_followed(self):
        self.write("Bare.tsx", 'import { Row } from "./parts";\nexport default function () { return <Row name="bare" />; }\n')
        self.write("Start.tsx", 'import Bare from "./Bare";\nexport const Start = () => <Bare />;\n')
        self.assertIn(("Bare.tsx#default", "parts.tsx#Row"), edges(self.graph("Start", file="Start.tsx")))


class PlanAndProofTest(ReactProject):
    """The proof of a page fails when its components differ from the plan's."""

    def compare(self, planned_page, built_page):
        """Compare the proof of `built_page` with the plan of `planned_page`, both starting from the page as it is."""
        def path(name):
            return os.path.join(self.root, name)

        def step(*args):
            r = run("node", *args)
            self.assertEqual(r.returncode, 0, r.stderr)

        for name, page in (("current", "page"), ("expected", planned_page), ("built", built_page)):
            shutil.copy(os.path.join(FIXTURES, "react", page, "Page.tsx"), self.root)
            step(EXTRACT, path("Page.tsx"), "--function", "Page", "--out", path(f"{name}.json"))
        step(os.path.join(SCRIPTS, "merge.mjs"), path("current.json"), path("expected.json"), path("plan.json"))
        step(os.path.join(SCRIPTS, "merge.mjs"), path("current.json"), path("built.json"), path("proof.json"))
        proof = read_json(path("proof.json"))
        self.write("proof.json", json.dumps({**proof, "kind": "call-tree"}))
        r = run("node", COMPARE, path("plan.json"), path("proof.json"))
        return r.returncode, r.stdout

    def test_the_planned_component_matches(self):
        self.assertEqual(self.compare("after", "after"), (0, ""))

    def test_a_planned_component_not_built_is_missing(self):
        code, out = self.compare("after", "page")
        self.assertEqual(code, 1)
        self.assertIn("missing node Footer\n", out)

    def test_a_component_nobody_planned_is_extra(self):
        self.assertEqual(self.compare("page", "after"), (1, "extra node Footer\n"))


if __name__ == "__main__":
    unittest.main()
