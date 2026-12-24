"""The stage suites again, with `advance`, `reopen` and `check` straight through `jig advance` instead of stage.py."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jig_binary  # noqa: E402
import test_stage  # noqa: E402
import test_stage_owner  # noqa: E402
import test_stage_record  # noqa: E402
import test_stage_stats  # noqa: E402
import test_transition_advance  # noqa: E402

setUpModule = jig_binary.setUpModule
SUITES = (test_stage.AdvanceTest, test_stage.KnowledgeTest, test_stage.ReopenTest, test_stage.CheckTest,
          test_stage.RetroNeedsPrTest, test_stage.RetroNeedsSignOffTest, test_stage.StayTest, test_stage.ProofTest,
          test_stage_owner.OwnerTest, test_stage_record.RecordTest, test_stage_record.TemplateTest,
          test_stage_stats.SingleTicket, test_stage_stats.Failures)
EXTRA = {"advance": ["--approved"], "reopen": ["--reopen"], "check": ["--check"]}


class ThroughJig:
    def command(self, args, repo, session):
        if args[0] not in EXTRA:
            return super().command(args, repo, session)
        return test_transition_advance.jig(["advance", *args[1:], *EXTRA[args[0]]], session)


def load_tests(loader, tests, _pattern):
    for suite in SUITES:
        through = type(f"{suite.__name__}ThroughJig", (ThroughJig, suite), {"__module__": __name__})
        tests.addTests(loader.loadTestsFromTestCase(through))
    return tests


if __name__ == "__main__":
    unittest.main()
