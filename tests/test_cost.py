"""Tests for the retro's cost.py: a run's tokens per session and phase. All fixtures are synthetic."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.join(ROOT, "skills", "retro", "scripts")
COST = os.path.join(HERE, "cost.py")
sys.path.insert(0, HERE)
import cost  # noqa: E402


def turn(session, message_id, at, cache_read=0, cache_write=0, output=0, uncached=0):
    return {"type": "assistant", "sessionId": session, "timestamp": f"2026-12-09T{at}Z",
            "message": {"id": message_id, "content": [{"type": "text", "text": "Working."}],
                        "usage": {"input_tokens": uncached, "cache_creation_input_tokens": cache_write,
                                  "cache_read_input_tokens": cache_read, "output_tokens": output}}}


class CostTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.run_data = os.path.join(self.root, "data")
        os.makedirs(os.path.join(self.run_data, "runs"))

    def tearDown(self):
        self.tmp.cleanup()

    def transcript(self, name, *entries, subagent_of=None):
        folder = os.path.join(self.root, subagent_of, "subagents") if subagent_of else self.root
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{name}.jsonl")
        with open(path, "w") as f:
            f.writelines(json.dumps(e) + "\n" for e in entries)
        return path

    def state(self, sessions, phases_of=None):
        state = {"run": "7", "sessions": sessions}
        if phases_of is not None:
            state["phases_of"] = phases_of
        with open(os.path.join(self.run_data, "runs", "7-implement.json"), "w") as f:
            json.dump(state, f)

    def run_cost(self, *paths):
        r = subprocess.run([sys.executable, "-I", COST, self.run_data, "7", *paths], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def two_sessions(self):
        a = self.transcript("aaaaaaaa-1",
                            turn("aaaaaaaa-1", "m1", "10:00:00", cache_write=1000, output=10),
                            turn("aaaaaaaa-1", "m1", "10:00:01", cache_write=1000, output=10),
                            turn("aaaaaaaa-1", "m2", "10:01:00", cache_read=1000, cache_write=200, output=20, uncached=5))
        self.transcript("agent-sub1", turn("agent-sub1", "s1", "10:00:30", cache_write=300, output=30),
                        subagent_of="aaaaaaaa-1")
        b = self.transcript("bbbbbbbb-2", turn("bbbbbbbb-2", "m3", "11:00:00", cache_read=4000, cache_write=100, output=40))
        return a, b

    def test_a_row_per_session_and_subagent_labelled_by_phase_with_messages_counted_once(self):
        a, b = self.two_sessions()
        self.state(["aaaaaaaa-1"], {"aaaaaaaa-1": ["grill", "plan"]})
        found = {r["name"]: r for r in cost.rows(self.run_data, "7", [a, b])}
        first = found["aaaaaaaa"]
        self.assertEqual((first["phase"], first["calls"], first["cache_write"], first["cache_read"], first["output"]),
                         ("grill, plan", 2, 1205, 1000, 30))
        self.assertEqual((first["first"], first["average"], first["peak"]), (1000, 1102, 1205))
        self.assertEqual((found["agent-sub1"]["phase"], found["agent-sub1"]["main"]), ("grill, plan", False))
        self.assertEqual(found["bbbbbbbb"]["phase"], "other")

    def test_a_run_without_state_is_unlabelled(self):
        a, _ = self.two_sessions()
        self.assertEqual({r["phase"] for r in cost.rows(self.run_data, "7", [a])}, {"unlabelled"})

    def test_a_session_argument_with_a_phase_labels_that_session(self):
        a, b = self.two_sessions()
        out = self.run_cost(a + "=build", b)
        self.assertIn("| aaaaaaaa | build |", out)
        self.assertIn("| agent-sub1 | build |", out.replace("↳ ", ""))
        self.assertIn("| bbbbbbbb | unlabelled |", out)

    def test_phase_shares_and_the_over_40_percent_flag(self):
        a, b = self.two_sessions()
        self.state(["aaaaaaaa-1"], {"aaaaaaaa-1": ["grill"]})
        found = cost.rows(self.run_data, "7", [a, b])
        self.assertEqual(cost.by_phase(found), [("grill", 2565), ("other", 4140)])
        self.assertIn("other is 62% of the run (over 40%)", cost.flags(found, 150_000))
        self.assertFalse([f for f in cost.flags(found, 150_000) if f.startswith("grill")])

    def test_average_context_over_the_guard_is_flagged(self):
        a, b = self.two_sessions()
        flagged = cost.flags(cost.rows(self.run_data, "7", [a, b]), 2000)
        self.assertIn("bbbbbbbb (unlabelled) averaged 4,100 tokens of context, above the context guard's 2,000", flagged)
        self.assertFalse([f for f in flagged if f.startswith("aaaaaaaa")])

    def test_the_threshold_comes_from_the_context_guard(self):
        with open(cost.CONTEXT_GUARD) as f:
            self.assertIn(f"THRESHOLD = {cost.guard_threshold():_}", f.read())

    def test_writes_the_cost_section_into_the_friction_log_and_replaces_it_on_a_rerun(self):
        a, b = self.two_sessions()
        log = os.path.join(self.run_data, "runs", "7.md")
        with open(log, "w") as f:
            f.write("# 7: x\n\n## Friction log\n| a |\n\n## Retro outcome\nkept\n")
        out = self.run_cost(a, b)
        self.assertIn("| aaaaaaaa | unlabelled | 2 | 1,205 | 1,000 | 30 | 1,000 / 1,102 / 1,205 |", out)
        self.assertIn("| ↳ agent-sub1 |", out)
        self.run_cost(a, b)
        with open(log) as f:
            text = f.read()
        self.assertEqual(text.count("## Cost"), 1)
        self.assertIn("## Retro outcome\nkept", text)
        self.assertIn("6,705 tokens over 2 session(s), 4 turns.", text)

    def test_a_run_data_path_under_home_is_expanded(self):
        a, b = self.two_sessions()
        r = subprocess.run([sys.executable, "-I", COST, "~/data", "7", a, b], capture_output=True, text=True,
                           env=dict(os.environ, HOME=self.root))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.run_data, "runs", "7.md")))


if __name__ == "__main__":
    unittest.main()
