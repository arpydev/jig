"""Tests that symbols which name their build target (rust-analyzer 1.101 on) read as the ones that don't."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "ast", "scripts"))

import extract_rust  # noqa: E402

SHOP, STD = "rust-analyzer cargo shop 0.1.0 ", "rust-analyzer cargo std https://github.com/rust-lang/rust/library/std "


def document(*symbols):
    return {"path": "src/lib.rs", "occurrences": [{"symbol": s, "definition": True, "line": 0} for s in symbols],
            "symbols": {s: {"kind": 17, "name": ""} for s in symbols}}


class WithoutTargetsTest(unittest.TestCase):
    def assert_reads(self, before, after):
        found = extract_rust.without_targets([document(*before)])
        self.assertEqual(found, [document(*after)])

    def test_every_kind_of_target_is_dropped(self):
        for target in ("lib/", "proc-macro/", "custom-build/", "bin/shop/", "bin/`odd.name`/", "example/demo/", "test/it/",
                       "bench/speed/"):
            with self.subTest(target):
                self.assert_reads([SHOP + target, SHOP + target + "orders/Order#", SHOP + target + "impl#[Thing]run()."],
                                  [SHOP + "crate/", SHOP + "orders/Order#", SHOP + "impl#[Thing]run()."])

    def test_a_module_named_like_a_target_is_kept(self):
        self.assert_reads([SHOP + "lib/", SHOP + "lib/lib/deep().", SHOP + "bin/shop/test/it/"],
                          [SHOP + "crate/", SHOP + "lib/deep().", SHOP + "test/it/"])

    def test_an_index_that_names_no_targets_is_unchanged(self):
        symbols = [SHOP + "crate/", SHOP + "lib/", SHOP + "lib/deep().", SHOP + "bin/shop/run()."]
        self.assert_reads(symbols, symbols)

    def test_the_standard_library_and_locals(self):
        self.assert_reads([SHOP + "lib/", STD + "lib/macros/println!", "local 0"],
                          [SHOP + "crate/", STD + "macros/println!", "local 0"])


if __name__ == "__main__":
    unittest.main()
