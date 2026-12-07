"""Tests for the retro's timing.py: where a run's time went, from its transcripts. All fixtures are synthetic."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.join(ROOT, "skills", "retro", "scripts")
sys.path.insert(0, HERE)
import lookups  # noqa: E402
import timing  # noqa: E402

SCRIPTS = {"drive.py": {"checks", "merge", "done"}, "lookups.py": set()}
SECRET = "sk-Fake9f8e7d6c5b4a"
PRIVATE = "/home/someone/private/notes.txt"


def t(clock, day=10):
    return f"2026-12-{day:02d}T{clock}Z"


def developer(at, text):
    return {"type": "user", "timestamp": t(at), "message": {"content": text}}


def call(at, call_id, name, tool_input):
    return {"type": "assistant", "timestamp": t(at), "message": {"content": [
        {"type": "tool_use", "id": call_id, "name": name, "input": tool_input}]}}


def bash(at, call_id, command, background=False):
    tool_input = {"command": command}
    if background:
        tool_input["run_in_background"] = True
    return call(at, call_id, "Bash", tool_input)


def result(at, call_id, text="ok"):
    return {"type": "user", "timestamp": t(at), "message": {"content": [
        {"type": "tool_result", "tool_use_id": call_id, "content": text}]}}


def reply(at, text="Done."):
    return {"type": "assistant", "timestamp": t(at), "message": {"content": [{"type": "text", "text": text}]}}


def part(at, message_id, block):
    """One line of an assistant message that Claude Code wrote over several lines, one content block each."""
    return {"type": "assistant", "timestamp": t(at), "message": {"id": message_id, "content": [block]}}


def notification(at, task_id, call_id=None):
    tag = f"<tool-use-id>{call_id}</tool-use-id>\n" if call_id else ""
    return developer(at, f"<task-notification>\n<task-id>{task_id}</task-id>\n{tag}<status>completed</status>\n"
                         f"<summary>Background command finished</summary>\n</task-notification>")


def queued_notification(at, task_id):
    return {"type": "attachment", "timestamp": t(at), "attachment": {"type": "queued_command", "prompt":
            f"<task-notification>\n<task-id>{task_id}</task-id>\n<status>completed</status>\n</task-notification>"}}


class Fixture(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)

    def write(self, relative, entries):
        path = os.path.join(self.folder, relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(json.dumps(e) + "\n" for e in entries)
            f.write("not json\n")
        return path

    def session(self, *entries, name="s1"):
        return self.write(f"{name}.jsonl", entries)

    def subagent(self, session, agent_id, tool_use_id, *entries):
        self.write(f"{session}/subagents/agent-{agent_id}.jsonl", entries)
        with open(os.path.join(self.folder, session, "subagents", f"agent-{agent_id}.meta.json"), "w") as f:
            json.dump({"toolUseId": tool_use_id, "agentType": "worker"}, f)

    def calls(self, found, agent=None):
        agents = found["agents"] if agent is None else [a for a in found["agents"] if a["name"] == agent]
        return [c for a in agents for c in a["calls"]]


class LanesTest(Fixture):
    def test_each_call_is_timed_and_put_in_one_lane_leaving_out_long_gaps(self):
        path = self.session(
            developer("09:00:00", "Build it"),
            bash("09:00:10", "c1", "python3 -I /x/skills/implement-spec/scripts/drive.py checks 32"),
            result("09:00:40", "c1"),
            call("09:00:45", "c2", "Read", {"file_path": "/x/a.py"}),
            result("09:00:47", "c2"),
            reply("09:01:00", "Shall I merge?"),
            developer("09:05:00", "yes"),
            call("10:00:00", "c3", "Grep", {"pattern": "x"}),
            result("10:00:01", "c3"),
        )
        calls = self.calls(timing.analyse([path], SCRIPTS))
        got = sorted((c["lane"], c["label"], c["seconds"]) for c in calls)
        self.assertEqual(got, [
            ("developer", "developer", 240.0),
            ("model", "model", 5.0),
            ("model", "model", 10.0),
            ("model", "model", 13.0),
            ("script", "drive.py checks", 30.0),
            ("tool", "Grep", 1.0),
            ("tool", "Read", 2.0),
        ], "the 55-minute think before the Grep is an idle gap, left out")

    def test_parallel_calls_in_one_message_count_the_model_time_once(self):
        path = self.session(
            developer("09:00:00", "Look"),
            call("09:00:20", "a", "Read", {"file_path": "a"}),
            call("09:00:20", "b", "Read", {"file_path": "b"}),
            result("09:00:21", "a"), result("09:00:22", "b"),
        )
        found = timing.analyse([path], SCRIPTS)
        self.assertEqual([c["seconds"] for c in self.calls(found) if c["lane"] == "model"], [20.0])
        self.assertEqual(found["lanes"]["model"], 20.0)
        self.assertEqual(found["lanes"]["tool"], 2.0, "the two reads overlap, so the lane counts 2 s, not 3 s")


    def test_a_message_split_over_several_lines_is_model_time_up_to_its_call_or_its_last_line(self):
        path = self.session(
            developer("09:00:00", "Write it"),
            part("09:00:02", "m1", {"type": "thinking", "thinking": "Plan."}),
            part("09:00:05", "m1", {"type": "text", "text": "Writing the file."}),
            part("09:00:40", "m1", {"type": "tool_use", "id": "w1", "name": "Write", "input": {"file_path": "a"}}),
            result("09:00:41", "w1"),
            part("09:00:43", "m2", {"type": "thinking", "thinking": "Done?"}),
            part("09:00:50", "m2", {"type": "text", "text": "Written."}),
            developer("09:01:50", "Thanks"),
        )
        calls = self.calls(timing.analyse([path], SCRIPTS))
        self.assertEqual(sorted((c["lane"], c["seconds"]) for c in calls),
                         [("developer", 60.0), ("model", 9.0), ("model", 40.0), ("tool", 1.0)])


class SubagentTest(Fixture):
    def test_a_subagents_calls_are_counted_under_it_through_its_meta_file(self):
        main = self.session(
            developer("09:00:00", "Go"),
            call("09:00:10", "c4", "Agent", {"subagent_type": "worker", "description": "build"}),
            result("09:03:10", "c4"),
        )
        self.subagent("s1", "abc12345", "c4",
                      developer("09:00:12", "Build ticket 1"),
                      bash("09:00:20", "d1", "python3 drive.py merge 32 1"),
                      result("09:00:50", "d1"))
        found = timing.analyse([main], SCRIPTS)
        self.assertEqual(len(found["agents"]), 2)
        sub = [a for a in found["agents"] if a["parent"]][0]
        self.assertEqual(sub["parent"], (found["agents"][0]["name"], "c4"))
        self.assertEqual(sorted(c["label"] for c in sub["calls"]), ["drive.py merge", "model"])
        self.assertNotIn("drive.py merge", [c["label"] for c in found["agents"][0]["calls"]])
        self.assertEqual(sub["seconds"], 38.0, "8 s of model time, then the 30 s merge; the prompt isn't developer time")

    def test_a_foreground_agent_call_is_left_out_of_the_lanes_as_its_subagent_counts_there(self):
        main = self.session(
            developer("09:00:00", "Go"),
            call("09:00:10", "c4", "Agent", {"subagent_type": "worker", "description": "build"}),
            result("09:03:10", "c4"),
        )
        self.subagent("s1", "abc12345", "c4",
                      developer("09:00:12", "Build ticket 1"),
                      bash("09:00:20", "d1", "python3 drive.py merge 32 1"),
                      result("09:00:50", "d1"))
        found = timing.analyse([main], SCRIPTS)
        self.assertEqual(found["lanes"], {"model": 18.0, "script": 30.0, "tool": 0, "developer": 0})
        self.assertLessEqual(sum(found["lanes"].values()), found["total"])


class BackgroundTest(Fixture):
    def test_a_background_call_runs_to_its_notification_and_is_not_the_waiting_agents_time(self):
        path = self.session(
            developer("09:00:00", "Check"),
            bash("09:00:10", "c3", "python3 drive.py checks 32", background=True),
            result("09:00:11", "c3", "Command running in background with ID: bg1"),
            reply("09:00:20", "Waiting."),
            notification("09:02:11", "bg1", "c3"),
            reply("09:02:15", "Checks passed."),
        )
        found = timing.analyse([path], SCRIPTS)
        [checks] = [c for c in self.calls(found) if c["label"] == "drive.py checks"]
        self.assertEqual((checks["seconds"], checks["background"]), (121.0, True))
        self.assertEqual(found["agents"][0]["seconds"], 10.0 + 9.0 + 4.0, "model time only")
        self.assertNotIn("developer", [c["lane"] for c in self.calls(found)], "a notification isn't the developer")
        self.assertEqual(found["scripts"]["drive.py checks"], {"calls": 1, "seconds": 121.0})

    def test_a_notification_with_only_a_task_id_is_matched_through_the_launch_result(self):
        path = self.session(
            developer("09:00:00", "Check"),
            bash("09:00:10", "c3", "python3 drive.py checks 32", background=True),
            result("09:00:11", "c3", "Command running in background with ID: bg7"),
            notification("09:01:10", "bg7"),
        )
        [checks] = [c for c in self.calls(timing.analyse([path], SCRIPTS)) if c["label"] == "drive.py checks"]
        self.assertEqual(checks["seconds"], 60.0)


    def test_a_notification_queued_as_an_attachment_ends_the_background_call(self):
        path = self.session(
            developer("09:00:00", "Check"),
            bash("09:00:10", "c3", "python3 drive.py checks 32", background=True),
            result("09:00:11", "c3", "Command running in background with ID: bg2"),
            call("09:00:20", "r1", "Read", {"file_path": "a"}),
            queued_notification("09:02:30", "bg2"),
            result("09:02:40", "r1"),
        )
        [checks] = [c for c in self.calls(timing.analyse([path], SCRIPTS)) if c["label"] == "drive.py checks"]
        self.assertEqual(checks["seconds"], 140.0)


    def test_a_background_call_ends_at_its_last_notification(self):
        path = self.session(
            developer("09:00:00", "Review"),
            call("09:00:10", "c5", "Agent", {"description": "review", "run_in_background": True}),
            result("09:00:11", "c5", "Async agent launched. agentId: ag5"),
            notification("09:01:00", "ag5", "c5"),
            reply("09:01:05", "Still running."),
            queued_notification("09:03:00", "ag5"),
        )
        [review] = [c for c in self.calls(timing.analyse([path], SCRIPTS)) if c["label"] == "Agent"]
        self.assertEqual(review["seconds"], 170.0)


    def test_a_notification_in_the_next_session_file_ends_a_call_launched_before_the_resume(self):
        """The first notification is an interim one; the call runs to the last, after the resume."""
        first = self.session(
            developer("09:00:00", "Check"),
            bash("09:00:10", "c6", "python3 drive.py checks 32", background=True),
            result("09:00:11", "c6", "Command running in background with ID: bg9"),
            notification("09:01:00", "bg9", "c6"),
            name="s1")
        second = self.session(
            developer("09:04:00", "Carry on"),
            notification("09:05:10", "bg9"),
            name="s2")
        [checks] = [c for c in self.calls(timing.analyse([first, second], SCRIPTS)) if c["label"] == "drive.py checks"]
        self.assertEqual(checks["seconds"], 300.0)


class ScriptsTest(Fixture):
    def test_script_runs_are_totalled_by_script_and_subcommand(self):
        path = self.session(
            developer("09:00:00", "Go"),
            bash("09:00:01", "a", "python3 -I /x/drive.py --quiet checks 32"), result("09:00:11", "a"),
            bash("09:00:12", "b", "cd /repo && python3 drive.py -v merge 32 1"), result("09:00:32", "b"),
            bash("09:00:33", "c", "drive.py checks 32"), result("09:00:53", "c"),
            bash("09:00:54", "d", f"python3 lookups.py {PRIVATE}"), result("09:00:55", "d"),
        )
        self.assertEqual(timing.analyse([path], SCRIPTS)["scripts"], {
            "drive.py checks": {"calls": 2, "seconds": 30.0},
            "drive.py merge": {"calls": 1, "seconds": 20.0},
            "lookups.py": {"calls": 1, "seconds": 1.0},
        })


class ScriptsInTest(unittest.TestCase):
    """lookups.scripts_in, which timing.py labels script runs with."""

    def setUp(self):
        self.scripts = lookups.workflow_scripts(lookups.skills_root())

    def test_each_script_knows_the_subcommands_its_source_defines(self):
        self.assertLessEqual({"checks", "merge", "done"}, set(self.scripts["drive.py"]))
        self.assertLessEqual({"status", "record", "path"}, set(self.scripts["knowledge.py"]))
        self.assertEqual(set(self.scripts["parallel_tests.py"]), set())
        self.assertLessEqual({"check", "lower", "list"}, set(self.scripts["ratchet.py"]), "added in a loop")
        self.assertLessEqual({"next", "status"}, set(self.scripts["drive.py"]), "added in a loop")

    def test_a_subcommand_is_only_a_word_the_script_defines(self):
        for command, expected in [
            ("python3 parallel_tests.py tests", ("parallel_tests.py", None)),
            ("python3 knowledge.py password hunter", ("knowledge.py", None)),
            ("python3 drive.py --run abc checks 32", ("drive.py", "checks")),
            ("python3 knowledge.py --repo x status", ("knowledge.py", "status")),
        ]:
            self.assertEqual(lookups.scripts_in(command, self.scripts), [expected], command)


    def test_a_heredoc_body_that_names_a_script_is_not_a_run(self):
        command = ("python3 drive.py note 32 - <<'EOF'\n| step | python3 drive.py merge 32 1 |\nEOF\n"
                   "cat > notes.md <<-END\n| python3 drive.py done 32 review |\n\tEND")
        self.assertEqual(lookups.scripts_in(command, self.scripts), [("drive.py", "note")])
        self.assertIsNone(timing.step_of(command))
        after = "python3 drive.py note 32 - <<'EOF'\n| a |\nEOF\necho noted && python3 drive.py done 32 pr"
        self.assertEqual(lookups.scripts_in(after, self.scripts), [("drive.py", "note"), ("drive.py", "done")])


class PhasesTest(Fixture):
    def test_phases_end_at_each_drive_done_step(self):
        path = self.session(
            developer("09:00:00", "Go"),
            bash("09:00:10", "a", "python3 drive.py checks 32"), result("09:01:10", "a"),
            bash("09:01:20", "b", "python3 drive.py done 32 tickets"), result("09:01:30", "b"),
            reply("09:02:00", "Stage A done."),
            developer("09:03:00", "Carry on"),
            bash("09:03:10", "c", "python3 drive.py done 32 review"), result("09:03:20", "c"),
            reply("09:03:50", "Reviewed."),
        )
        self.assertEqual(timing.analyse([path], SCRIPTS)["phases"],
                         [("tickets", 90.0), ("review", 110.0), ("after review", 30.0)])

    def test_the_step_is_read_from_the_drive_py_segment_of_a_piped_or_chained_command(self):
        path = self.session(
            developer("09:00:00", "Go"),
            bash("09:00:10", "a", "python3 drive.py done 32 tickets 2>&1 | tail -3"), result("09:00:20", "a"),
            bash("09:00:30", "b", "cd /repo && python3 drive.py done 32 review && echo ok"), result("09:00:40", "b"),
            bash("09:00:50", "c", "python3 drive.py done 32 pr; git status"), result("09:01:00", "c"),
            reply("09:01:10", "Done."),
        )
        self.assertEqual([name for name, _ in timing.analyse([path], SCRIPTS)["phases"]],
                         ["tickets", "review", "pr", "after pr"])

    def test_a_done_after_another_script_in_one_call_still_ends_a_phase(self):
        path = self.session(
            developer("09:00:00", "Go"),
            bash("09:00:10", "a", "python3 drive.py checks 32 && python3 drive.py done 32 tickets"),
            result("09:01:10", "a"),
            reply("09:01:20", "Done."),
        )
        found = timing.analyse([path], SCRIPTS)
        self.assertEqual(found["phases"], [("tickets", 70.0), ("after tickets", 10.0)])
        self.assertEqual(found["scripts"], {"drive.py checks": {"calls": 1, "seconds": 60.0}},
                         "a call that runs several scripts is labelled by its first")

    def test_only_the_orchestrators_done_calls_end_a_phase(self):
        main = self.session(
            developer("09:00:00", "Go"),
            call("09:00:10", "c4", "Agent", {"subagent_type": "worker", "description": "review"}),
            result("09:02:10", "c4"),
            bash("09:02:20", "a", "python3 drive.py done 32 review"), result("09:02:30", "a"),
            reply("09:02:40", "Reviewed."),
        )
        self.subagent("s1", "abc12345", "c4",
                      developer("09:00:12", "Review"),
                      bash("09:00:20", "d1", "python3 drive.py done 32 tickets"), result("09:00:30", "d1"),
                      bash("09:00:40", "d2", "python3 -c 'print(1); drive.py done 32 $x'"), result("09:00:50", "d2"))
        self.assertEqual([name for name, _ in timing.analyse([main], SCRIPTS)["phases"]], ["review", "after review"],
                         "a subagent testing the driver, or quoted code naming it, marks no step")

    def test_a_driver_path_held_in_a_shell_variable_is_still_seen(self):
        path = self.session(
            developer("09:00:00", "Go"),
            bash("09:00:10", "a", "D=~/.claude/skills/implement-spec/scripts/drive.py; python3 $D done 32 pr; "
                                  "python3 \"${D}\" cleanup 32"), result("09:00:20", "a"),
            reply("09:00:30", "Done."),
        )
        found = timing.analyse([path], SCRIPTS)
        self.assertEqual([name for name, _ in found["phases"]], ["pr", "after pr"])
        self.assertIn("drive.py done", found["scripts"])

    def test_a_call_marking_two_steps_after_a_heredoc_names_both(self):
        path = self.session(
            developer("09:00:00", "Go"),
            bash("09:00:10", "a", "cat > e2e.md <<'EOF'\nall passed\nEOF\nD=/x/drive.py; python3 $D done 32 review; "
                                  "python3 $D done 32 e2e"), result("09:00:20", "a"),
            reply("09:00:30", "Done."),
        )
        self.assertEqual([name for name, _ in timing.analyse([path], SCRIPTS)["phases"]],
                         ["review, e2e", "after review, e2e"])

    def test_a_run_without_the_driver_is_split_at_developer_messages(self):
        path = self.session(
            developer("09:00:00", "Go"),
            call("09:00:10", "a", "Read", {"file_path": "a"}), result("09:00:20", "a"),
            reply("09:00:30", "Read it."),
            developer("09:01:30", "And?"),
            reply("09:01:40", "That's all."),
        )
        self.assertEqual(timing.analyse([path], SCRIPTS)["phases"], [("part 1", 90.0), ("part 2", 10.0)])


    def test_command_output_interrupts_and_summaries_are_not_developer_messages(self):
        path = self.session(
            developer("09:00:00", "Go"),
            call("09:00:10", "a", "Read", {"file_path": "a"}), result("09:00:20", "a"),
            reply("09:00:30", "Read it."),
            developer("09:01:00", "<local-command-stdout>Set the model</local-command-stdout>"),
            developer("09:01:10", "[Request interrupted by user]"),
            developer("09:01:20", "This session is being continued from a previous conversation that ran out of "
                                  "context. The summary below covers the earlier part."),
            developer("09:01:30", "<command-message>review</command-message>\n<command-name>/review</command-name>"),
            developer("09:02:30", "And?"),
            reply("09:02:40", "That's all."),
        )
        found = timing.analyse([path], SCRIPTS)
        self.assertEqual([c["seconds"] for c in self.calls(found) if c["lane"] == "developer"], [120.0])
        self.assertEqual(found["phases"], [("part 1", 150.0), ("part 2", 10.0)])


class HistoryTest(Fixture):
    def test_a_rerun_keeps_lines_it_cannot_read_as_they_were(self):
        path = os.path.join(self.folder, "timing.jsonl")
        with open(path, "w") as f:
            f.write('not json\n5\n{"run": "31", "scripts": {}}\n{"run": "32", "minutes": 1}\n')
        lines = timing.record(path, {"run": "32", "minutes": 2})
        with open(path) as f:
            self.assertEqual(f.read(), 'not json\n5\n{"run": "31", "scripts": {}}\n{"run": "32", "minutes": 2}\n')
        self.assertEqual([line["run"] for line in lines], ["31", "32"])

    def test_a_write_that_fails_leaves_the_old_file_whole(self):
        path = os.path.join(self.folder, "timing.jsonl")
        before = '{"run": "31", "minutes": 1}\n{"run": "30", "minutes": 1}\n'
        with open(path, "w") as f:
            f.write(before)
        with self.assertRaises(UnicodeEncodeError):
            timing.record(path, {"run": "31", "skill": "\ud800"})
        with open(path) as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(sorted(os.listdir(self.folder)), ["timing.jsonl"])

    def test_the_flag_skips_lines_and_entries_it_cannot_read(self):
        lines = [5, "text", {"run": "r1", "scripts": {"drive.py checks": {"calls": 1}}},
                 {"run": "r2", "scripts": "x"}, {"run": "r3", "scripts": {"drive.py checks": 7}},
                 {"run": "r4", "scripts": {"drive.py checks": {"calls": 0, "seconds": 3}}},
                 {"run": "r5", "scripts": {"drive.py checks": {"calls": 1, "seconds": 10}}}]
        line = {"run": "32", "scripts": {"drive.py checks": {"calls": 1, "seconds": 20}}}
        self.assertEqual(timing.flags(line, lines), [("drive.py checks", 20.0, 10.0)])


class CommandTest(Fixture):
    """Runs timing.py the way the retro does: `python3 -I timing.py <runData> <run> <sessions...>`."""

    def setUp(self):
        super().setUp()
        self.run_data = os.path.join(self.folder, "runData")
        os.makedirs(os.path.join(self.run_data, "runs"))
        with open(os.path.join(self.run_data, "runs", "32.md"), "w") as f:
            f.write("# 32: timing\n\nSkill: implement-spec\n")
        self.home = os.path.join(self.folder, "home")
        os.makedirs(self.home)

    def fixture_run(self):
        main = self.session(
            developer("09:00:00", "Go"),
            bash("09:00:10", "a", f"python3 -I /x/drive.py --token={SECRET} checks 32 {PRIVATE}"),
            result("09:01:00", "a", "RESULT-CONTENT-checks"),
            call("09:01:05", "b", "Read", {"file_path": PRIVATE}), result("09:01:06", "b", "RESULT-CONTENT-read"),
            bash("09:01:10", "c", f"python3 drive.py {SECRET} 32"), result("09:01:11", "c"),
            call("09:01:20", "d", "Agent", {"subagent_type": "worker", "description": "build"}),
            result("09:02:20", "d"),
            reply("09:02:30", "Merged."),
        )
        self.subagent("s1", "abc12345", "d",
                      developer("09:01:21", "Build ticket 1"),
                      bash("09:01:25", "e", "python3 drive.py merge 32 1"), result("09:01:55", "e"))
        return main

    def timing(self, run, *paths):
        env = dict(os.environ, CLAUDE_HOME=self.home)
        return subprocess.run([sys.executable, "-I", os.path.join(HERE, "timing.py"), self.run_data, run, *paths],
                              capture_output=True, text=True, env=env)

    def page(self, run="32"):
        with open(os.path.join(self.run_data, "runs", f"{run}-timing.html"), encoding="utf-8") as f:
            return f.read()

    def lines(self):
        with open(os.path.join(self.run_data, "timing.jsonl"), encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    def test_the_page_is_self_contained_with_a_lane_per_agent_and_every_chart(self):
        r = self.timing("32", self.fixture_run())
        self.assertEqual(r.returncode, 0, r.stderr)
        page = self.page()
        self.assertNotIn("http", page.lower())
        for external in ("src=", "href=", "@import", "url("):
            self.assertNotIn(external, page)
        self.assertEqual(page.count('class="lane"'), 2)
        for name in ("s1", "agent-abc12345"):
            self.assertIn(f">{name}</text>", page)
        for heading in ("Phases", "Scripts", "Trend"):
            self.assertIn(f"<h2>{heading}", page)
        self.assertIn("<title>drive.py merge · 30 s</title>", page, "a bar in the subagent's lane")
        self.assertIn("<title>part 1: 2.5 min</title>", page, "the phase chart")
        self.assertIn("<title>drive.py checks: 50 s · 1 call</title>", page, "the script chart")
        self.assertIn("<title>32 · total: 2.5 min</title>", page, "the trend")
        self.assertIn("runs/32-timing.html", r.stdout)

    def test_the_swimlane_axis_closes_up_an_idle_gap_and_marks_it(self):
        main = self.session(
            developer("09:00:00", "Go"),
            bash("09:00:10", "a", "python3 drive.py checks 32"), result("09:01:00", "a"),
            reply("09:01:10", "Checked."),
            developer("11:01:10", "And now?"),
            call("11:01:20", "b", "Read", {"file_path": "a"}), result("11:01:30", "b"),
            reply("11:02:00", "Read it."),
        )
        self.assertEqual(self.timing("32", main).returncode, 0)
        lanes = self.page().split("<h2>Agents")[1].split("<h2>Phases")[0]
        ticks = [int(n) for n in re.findall(r">(\d+) min</text>", lanes)]
        self.assertEqual(max(ticks), 2, "two busy minutes, not the two idle hours")
        self.assertIn("<title>idle 120 min</title>", lanes)

    def test_no_label_shows_command_text_a_folder_or_a_result(self):
        r = self.timing("32", self.fixture_run())
        self.assertEqual(r.returncode, 0, r.stderr)
        for text in (self.page(), r.stdout, json.dumps(self.lines())):
            for secret in (SECRET, "/home/someone", "private/", "RESULT-CONTENT", "--token"):
                self.assertNotIn(secret, text)
        self.assertIn("drive.py checks", r.stdout)

    def test_each_run_has_one_line_with_the_listed_fields_and_a_rerun_replaces_it(self):
        with open(os.path.join(self.run_data, "timing.jsonl"), "w") as f:
            f.write(json.dumps({"run": "31", "date": "2026-12-01", "skill": "implement", "minutes": 5,
                                "lanes": {}, "phases": {}, "scripts": {}}) + "\n")
        main = self.fixture_run()
        self.assertEqual(self.timing("32", main).returncode, 0)
        self.assertEqual(self.timing("32", main).returncode, 0)
        lines = self.lines()
        self.assertEqual([line["run"] for line in lines], ["31", "32"])
        line = lines[1]
        self.assertEqual(sorted(line), ["date", "lanes", "minutes", "phases", "run", "scripts", "skill"])
        self.assertEqual((line["date"], line["skill"]), ("2026-12-10", "implement-spec"))
        self.assertEqual(line["scripts"]["drive.py merge"], {"calls": 1, "seconds": 30.0})
        self.assertEqual(line["scripts"]["drive.py checks"], {"calls": 1, "seconds": 50.0})
        self.assertEqual(line["lanes"]["script"], round((50 + 1 + 30) / 60, 1))
        self.assertEqual(line["minutes"], 2.5)
        self.assertIn("<title>31 · total: 5 min</title>", self.page(), "the trend reads every run's line")

    def history(self):
        rows = [("r1", {"calls": 1, "seconds": 1}), ("r2", {"calls": 2, "seconds": 80}), ("r3", {"calls": 2, "seconds": 80}),
                ("r4", {"calls": 1, "seconds": 10}), ("r5", {"calls": 1, "seconds": 10}), ("r6", {"calls": 2, "seconds": 80})]
        with open(os.path.join(self.run_data, "timing.jsonl"), "w") as f:
            for run, checks in rows:
                scripts = {"drive.py checks": checks}
                if run != "r6":
                    scripts["drive.py merge"] = {"calls": 1, "seconds": 20}
                f.write(json.dumps({"run": run, "date": "2026-12-01", "skill": "implement-spec", "minutes": 9,
                                    "lanes": {}, "phases": {}, "scripts": scripts}) + "\n")

    def test_the_summary_prints_the_top_five_and_flags_scripts_half_again_above_their_median(self):
        self.history()
        r = self.timing("32", self.fixture_run())
        self.assertEqual(r.returncode, 0, r.stderr)
        top = r.stdout.split("Slowest:")[1].split("\n\n")[0].strip().splitlines()
        self.assertEqual([row.split(". ", 1)[1].split(":")[0] for row in top],
                         ["drive.py checks", "drive.py merge", "Read", "drive.py"],
                         "scripts and tools only; the Agent call's time is its subagent's")
        flagged = r.stdout.split("Slower than usual")[1]
        self.assertIn("drive.py merge", flagged, "30 s against a median of 20 s: exactly 50% above")
        self.assertNotIn("drive.py checks", flagged, "50 s against a median of 40 s over the last five runs")

    def test_a_missing_transcript_fails_loudly(self):
        r = self.timing("32", os.path.join(self.folder, "no-such.jsonl"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("No such transcript", r.stderr)


if __name__ == "__main__":
    unittest.main()
