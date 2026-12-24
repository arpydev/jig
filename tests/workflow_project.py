"""The disposable project the workflow command tests share: the core's own skills, a pack's step additions for every
step, the worker agent, and saved runs. Built on fake_host.py, so no real host ever starts."""
import json
import os

from fake_host import CORE, Project, write

SPEC_STEPS = ("explore", "tickets", "review", "e2e", "grade", "pr", "cleanup", "retro")
SKILLS = ("to-spec", "to-tickets", "implement-spec", "implement", "review-change", "retro", "grade-run",
          "setup-workflow")
STEPS = ("spec", "tickets", "build", "verify", "review", "retro")


class Workflows(Project):
    def setUp(self):
        super().setUp()
        for skill in SKILLS:
            os.symlink(os.path.join(CORE, "skills", skill), os.path.join(self.home, "skills", skill))
        self.agent = os.path.join(self.home, "agents", "worker.md")
        write(self.agent, "worker\n")
        self.settings = {"runData": self.data, "steps": {"grill": ["skill:pack-questions"]}}
        for step in STEPS:
            self.settings["steps"][step] = ["skill:pack-questions", f"docs/pack {step}.md"]
            write(os.path.join(self.root, "docs", f"pack {step}.md"), f"{step}\n")
        self.save_settings()

    def save_settings(self, **values):
        self.settings.update(values)
        write(os.path.join(self.root, ".jig", "workflow.json"), json.dumps(self.settings))

    def run_file(self, name):
        return os.path.join(self.data, "runs", name)

    def spec_run(self, run="s9", done=(), **values):
        steps = {step: {"state": "done" if step in done else "pending"} for step in SPEC_STEPS}
        tickets = {"1": {"title": "One", "status": "merged", "blockedBy": []},
                   "2": {"title": "Two", "status": "pending", "blockedBy": []}}
        state = {"spec": run, "tickets": tickets, "steps": steps, "sessions": [], **values}
        write(self.run_file(f"{run}-state.json"), json.dumps(state))

    def ticket_run(self, run="7", phase="retro", sessions=("s1",), **values):
        state = {"run": run, "phase": phase, "sessions": list(sessions), "ended_sessions": [], "stay": [],
                 "hosts": dict.fromkeys(sessions, "claude"), **values}
        write(self.run_file(f"{run}-implement.json"), json.dumps(state))

    def transcript(self, session="s1", text=None):
        row = {"type": "user", "message": {"role": "user", "content": "Take ticket 7."}}
        write(os.path.join(self.home, "projects", "-repo", f"{session}.jsonl"),
              json.dumps(row) + "\n" if text is None else text)

    def grill(self, idea="x", host="claude", **changes):
        """A finished grill, with its record changed: returns the record."""
        known = {r["id"] for r in self.records()}
        code, shown = self.terminal("grill", "--host", host, idea)
        self.assertEqual(code, 0, shown)
        [record] = [r for r in self.records() if r["id"] not in known]
        return self.change(record, **changes)

    def change(self, record, **changes):
        record.update(changes)
        write(os.path.join(self.data, "launches", record["id"] + ".json"), json.dumps(record))
        return record

    def nothing_started(self, calls=0):
        self.assertEqual(len(self.calls()), calls)
        self.assertEqual([r["status"] for r in self.records()].count("launched"), 0)
