import json
import os
import shutil
import sys
import unittest

from test_ast import SETTINGS
from test_call_tree import CORE, EXTRACT, FIXTURES, FixtureProject, edges
from test_status_flow import run

DRIVE = os.path.join(CORE, "skills", "implement-spec", "scripts", "drive.py")


class ReactProject(FixtureProject):
    """The call-tree project with a React page in two files and the tiny-ui package."""

    def setUp(self):
        super().setUp()
        shutil.copytree(os.path.join(FIXTURES, "react", "page"), self.root, dirs_exist_ok=True)
        shutil.copytree(os.path.join(FIXTURES, "packages", "tiny-ui"), os.path.join(self.root, "node_modules", "tiny-ui"))

    def edges_from(self, function, file, text):
        self.write(file, text)
        return edges(self.graph(function, file=file))


class ComponentTest(ReactProject):
    """extract.mjs follows the components a React component renders."""

    OWN = {("Page.tsx#Page", "parts.tsx#Row"), ("Page.tsx#Page", "parts.tsx#Details"),
           ("parts.tsx#Details", "parts.tsx#Row"), ("parts.tsx#Row", "parts.tsx#shorten")}

    def own_edges(self):
        return {(a, b) for a, b in edges(self.graph("Page", file="Page.tsx")) if not b.startswith("tiny-ui")}

    def test_rendered_components_are_followed_across_files(self):
        self.assertEqual(self.own_edges(), self.OWN)

    def test_a_tsconfig_that_only_references_others_still_reads_component_files(self):
        self.write("tsconfig.json", json.dumps({"files": [], "references": [{"path": "./tsconfig.app.json"}]}))
        self.assertEqual(self.own_edges(), self.OWN)

    def test_a_package_component_is_an_end_point_under_its_own_name(self):
        graph = self.graph("Page", file="Page.tsx")
        package = {(a, b) for a, b in edges(graph) if "tiny-ui" in a + b}
        self.assertEqual(package, {("Page.tsx#Page", "tiny-ui#Card"), ("Page.tsx#Page", "tiny-ui#Card.Section"),
                                   ("parts.tsx#Row", "tiny-ui#Text")})
        self.assertEqual({n["group"] for n in graph["nodes"] if n["id"].startswith("tiny-ui")}, {"tiny-ui"})

    def test_parts_of_two_package_components_stay_apart(self):
        found = self.edges_from("Start", "Start.tsx", 'import { Menu, Popover } from "tiny-ui";\n'
                                "export const Start = () => [<Menu.Target />, <Popover.Target />];\n")
        self.assertEqual(found, {("Start.tsx#Start", "tiny-ui#Menu.Target"), ("Start.tsx#Start", "tiny-ui#Popover.Target")})

    def test_a_whole_package_import_adds_nothing_to_the_name(self):
        found = self.edges_from("Start", "Start.tsx", 'import * as UI from "tiny-ui";\n'
                                "export const Start = () => [<UI.Text />, <UI.Menu.Target />];\n")
        self.assertEqual(found, {("Start.tsx#Start", "tiny-ui#Text"), ("Start.tsx#Start", "tiny-ui#Menu.Target")})

    def test_a_component_from_a_prop_or_picked_at_run_time_is_left_out(self):
        labels = {n["label"] for n in self.graph("Page", file="Page.tsx")["nodes"]}
        self.assertEqual(labels, {"Page", "Row", "Details", "shorten", "Card", "Card.Section", "Text"})

    def test_a_component_variable_that_can_be_reassigned_is_left_out(self):
        found = self.edges_from("Start", "Start.tsx", 'import { Open } from "./parts";\n'
                                "export function Start({ open }: { open: boolean }) {\n"
                                "  let Picked = () => <p />;\n  if (open) Picked = Open;\n  return <Picked />;\n}\n")
        self.assertEqual(found, set())

    def test_a_class_component_is_followed_through_its_render_method_only(self):
        found = self.edges_from("Start", "Old.tsx", 'import { Row } from "./parts";\n'
                                "class Old { Part() { return null; } render() { return [<Row name=\"old\" />, <this.Part />]; } }\n"
                                "export const Start = () => <Old />;\n")
        self.assertEqual({b for a, b in found if a == "Old.tsx#Old.render"}, {"parts.tsx#Row"})

    def test_a_default_export_without_a_name_is_followed(self):
        self.write("Bare.tsx", 'import { Row } from "./parts";\nexport default function () { return <Row name="bare" />; }\n')
        found = self.edges_from("Start", "Start.tsx", 'import Bare from "./Bare";\nexport const Start = () => <Bare />;\n')
        self.assertIn(("Bare.tsx#default", "parts.tsx#Row"), found)


class PlanAndProofTest(ReactProject):
    """The proof of a page fails at the checkpoint when its components differ from the plan's."""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.root, ".claude"))
        self.write(".claude/workflow.json", json.dumps(SETTINGS))

    def diagram(self, which, after, *args):
        return run(sys.executable, DRIVE, "diagram", "264", which, self.tree("page"), self.tree(after), *args, "--repo", self.root)

    def tree(self, version):
        out = os.path.join(self.root, f"{version}.json")
        shutil.copy(os.path.join(FIXTURES, "react", version, "Page.tsx"), self.root)
        r = run("node", EXTRACT, os.path.join(self.root, "Page.tsx"), "--function", "Page", "--out", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        return out

    def prove(self, planned, built):
        r = self.diagram("plan", planned)
        self.assertEqual(r.returncode, 0, r.stderr)
        return self.diagram("proof", built, "--kind", "call-tree")

    def test_the_planned_component_matches(self):
        r = self.prove("after", "after")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_planned_component_not_built_is_missing(self):
        r = self.prove("after", "page")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("missing node Footer\n", r.stdout)

    def test_a_component_nobody_planned_is_extra(self):
        r = self.prove("page", "after")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("extra node Footer\n", r.stdout)


if __name__ == "__main__":
    unittest.main()
