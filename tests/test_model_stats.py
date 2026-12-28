"""The saved stats name the model of each session and subagent, with its tokens by model, on both hosts."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "retro" / "scripts"))
import stage_stats  # noqa: E402
import timing  # noqa: E402
from test_stage_stats import lines, work, write_session  # noqa: E402
from test_timing import spent  # noqa: E402


def on(model, entry):
    entry["message"]["model"] = model
    return entry


def codex(at, response, model, uncached, output):
    return [{"type": "response_item", "timestamp": at, "payload": {"type": "reasoning", "summary": []}},
            {"type": "token_usage_record", "timestamp": at, "payload": {
                "response_id": response, "usage": {"input_tokens": uncached, "output_tokens": output},
                **({"model": model} if model else {})}}]


def saved(path):
    """The entry a stage end saves for the transcript, and the agents later read back from it."""
    entry = json.loads(json.dumps(stage_stats.encoded(timing.read_agents([str(path)], {}))))
    return entry, stage_stats.decoded(entry["agents"][0]["id"], entry)


def used(cache_read, cache_write, output):
    return {"cache_read": cache_read, "cache_write": cache_write, "output": output}


class ModelStats(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)

    def test_a_claude_session_with_two_models_and_a_subagent_on_a_third(self):
        entries = [on("opus", spent("10:00:00", "a", 100, 20, 7)), on("sonnet", spent("10:00:05", "b", 200, 30, 9)),
                   on("opus", spent("10:00:10", "c", 300, 40, 11)), on("<synthetic>", spent("10:00:15", "d"))]
        path = write_session(self.home, "s1", entries)
        (self.home / "projects/project/s1/subagents/agent-0123456789.jsonl").write_text(
            lines([on("haiku", spent("10:00:12", "sub", 50, 5, 3))]))
        entry, agents = saved(path)
        self.assertEqual([a["model"] for a in entry["agents"]],
                         [{"opus": used(400, 60, 18), "sonnet": used(200, 30, 9)}, {"haiku": used(50, 5, 3)}])
        self.assertEqual([a["model"] for a in agents], [a["model"] for a in entry["agents"]])
        self.assertEqual(entry["agents"][0]["tokens"]["cache_read"], 600)

    def test_a_codex_session_with_two_models(self):
        path = self.home / "rollout-2026-12-21T10-00-00-t.jsonl"
        path.write_text(lines([{"type": "session_meta", "timestamp": "2026-12-21T10:00:00Z", "payload": {"id": "t"}},
                               *codex("2026-12-21T10:00:01Z", "r1", "gpt-6", 10, 2),
                               *codex("2026-12-21T10:00:02Z", "r2", "gpt-6-mini", 20, 3),
                               *codex("2026-12-21T10:00:03Z", "r3", None, 5, 1)]))
        entry, _ = saved(path)
        self.assertEqual(entry["agents"][0]["model"],
                         {"gpt-6": used(0, 10, 2), "gpt-6-mini": used(0, 20, 3), "unknown": used(0, 5, 1)})

    def test_stats_saved_before_models_were_read_still_decode(self):
        entry, _ = saved(write_session(self.home, "s1", work("s1")))
        for agent in entry["agents"]:
            del agent["model"]
        self.assertEqual([a.get("model") for a in stage_stats.decoded("s1", entry)], [None, None])
