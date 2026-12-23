"""Tests for the code index's Rust answers when a package's library and binary declare items of the same name."""
import unittest

from test_code_index_rust import RustRepo

LIBRARY, OWN = "src/lib.rs", "src/main.rs"
ROOT = """pub fn greet() {}
pub struct Thing;
impl Thing {
    pub fn new() -> Thing { Thing }
    pub fn run(&self) {}
}
pub enum Size { Large }
"""
MODULES = {
    "glob": """use shop::*;
pub fn run() {
    greet();
    Thing::new().run();
}
""",
    "variant": """use shop::Size::*;
use super::*;
pub fn run() {
    greet();
    let _ = Large;
}
""",
    "explicit": """use shop::*;
use crate::{greet, Thing};
pub fn run() {
    greet();
    Thing::new().run();
    shop::greet();
}
""",
    "written": """use shop::*;
pub fn run() {
    crate::greet();
    super::greet();
    greet();
}
mod inner {
    use super::super::*;
    pub fn run() {
        self::greet();
    }
}
""",
    "spelled": """use shop as library;
use crate as root;
use shop::Thing;
pub fn run() {
    library::greet();
    root::greet();
    ::shop::greet();
    <Thing>::new();
}
""",
    "facade": "pub use shop::{greet, greet as hi, Thing};\n",
    "all": "pub use shop::*;\n",
    "chain": "pub use crate::facade::hi as hey;\npub use crate::all::*;\n",
    "round": "pub use crate::trip::*;\n",
    "trip": "pub use crate::round::*;\npub use shop::*;\n",
    "own_facade": "pub use crate::greet;\n",
    "user": """use crate::facade::{self, greet, Thing};
use crate::facade::hi;
use crate::{all, chain, own_facade, round};
pub fn run() {
    greet();
    hi();
    facade::greet();
    all::greet();
    chain::hey();
    chain::greet();
    round::greet();
    own_facade::greet();
    Thing::new().run();
}
"""}
MAIN = f"""{ROOT}use shop::*;
{"".join(f"mod {name};" for name in MODULES)}
fn main() {{
    greet();
    user::run();
}}
"""


class SharedNamesTest(RustRepo):
    """A use in one of main.rs's modules means the item its path and imports lead to."""

    shared = True

    @staticmethod
    def make_repo(target, tool="rust-analyzer"):
        RustRepo.make_repo(target, tool)
        for name, text in {"lib": ROOT, "main": MAIN, **MODULES}.items():
            RustRepo.write(target, f"src/{name}.rs", text)

    def calls(self, name, file):
        return {e["line"]: e["from"] for e in self.query("callers", name)["results"] if e["file"] == file}

    def edges(self, module):
        """The lines where a module of main.rs's crate uses the library's root, and where it uses main.rs."""
        own = "shop[src/main.rs]"
        sites = {(d["from"], d["to"]): [s["line"] for s in d["sites"]] for d in self.query("graph")["dependencies"]}
        return sites.get((own + module, "shop"), []), sites.get((own + module, own), [])

    def test_a_glob_of_the_library_brings_in_the_librarys_items(self):
        self.assertEqual(self.calls("greet", "src/glob.rs"), {3: LIBRARY})
        self.assertEqual(self.edges("::glob"), ([1, 3, 4], []))

    def test_a_glob_of_an_enum_brings_in_its_variants_and_nothing_else(self):
        self.assertEqual(self.calls("greet", "src/variant.rs"), {4: OWN})
        self.assertIn(("src/variant.rs", 5, LIBRARY), self.rows(self.query("types", "Size.Large"), "file", "line", "from"))

    def test_an_explicit_import_wins_over_a_glob(self):
        self.assertEqual(self.calls("greet", "src/explicit.rs"), {4: OWN, 6: LIBRARY})
        self.assertEqual(self.calls("Thing.new", "src/explicit.rs"), {5: OWN})
        self.assertEqual(self.edges("::explicit"), ([1, 6], [2, 4, 5]))

    def test_a_path_from_crate_super_or_self_stays_the_binarys_beside_a_glob(self):
        self.assertEqual(self.calls("greet", "src/written.rs"), {3: OWN, 4: OWN, 5: LIBRARY, 10: OWN})

    def test_a_crate_under_another_name_is_still_that_crate(self):
        self.assertEqual(self.calls("greet", "src/spelled.rs"), {5: LIBRARY, 6: OWN, 7: LIBRARY})

    def test_a_name_the_module_declares_wins_over_a_glob(self):
        self.assertEqual(self.edges(""), ([8], []))

    def test_a_re_export_leads_to_what_it_names(self):
        self.assertEqual(self.calls("greet", "src/user.rs"), {**dict.fromkeys(range(5, 12), LIBRARY), 12: OWN})
        self.assertEqual(self.edges("::user"), ([1, 2, *range(5, 12), 13], [12]))
        self.assertEqual(self.rows(self.query("exports", "src/chain.rs"), "name", "from"), [("hey", LIBRARY), ("*", "src/all.rs")])

    def test_files_in_no_module_tree_stay_unreached(self):
        self.assertEqual(self.query("graph")["unreached"], ["src/orders.rs", "src/pricing.rs"])

    def test_a_types_methods_follow_the_type(self):
        for file, line in (("src/glob.rs", 4), ("src/user.rs", 13)):
            for method in ("Thing.new", "Thing.run"):
                with self.subTest(file=file, method=method):
                    self.assertEqual(self.calls(method, file), {line: LIBRARY})
        self.assertEqual(self.calls("Thing.new", "src/spelled.rs"), {8: LIBRARY})


class GlobCycleTest(RustRepo):
    """Modules that all glob each other are answered at once, not once per route between them."""

    def test_many_modules_that_glob_each_other(self):
        names = [f"part{n}" for n in range(30)]
        globs = "".join(f"pub use crate::{name}::*;\n" for name in names)
        for name in names:
            self.write(f"src/{name}.rs", globs + "pub fn run() { greet(); }\n")
        self.write("src/part29.rs", globs + "pub use shop::*;\n")
        self.write("src/lib.rs", ROOT)
        self.write("src/main.rs", ROOT + "".join(f"mod {name};\n" for name in names) + "fn main() {}\n")
        self.assertEqual(self.rows(self.query("callers", "greet"), "file", "from"), sorted((f"src/{name}.rs", LIBRARY) for name in names[:-1]))


if __name__ == "__main__":
    unittest.main()
