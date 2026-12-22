#!/usr/bin/env python3
"""Benchmark-only streamlined Python path: today's functions in one process, reading only.

  bench_py.py status SPEC     what `drive.py status SPEC` prints
  bench_py.py next SPEC       what `drive.py next SPEC` prints
  bench_py.py pre-tool        what hooks/stage-guard.py prints for the event on stdin

It reuses drive.py's cmd_status and cmd_next and stage-guard's main unchanged. The run it
hands them makes one git call, loads the settings once, reads the autonomy level from the ledger in
process, never marks the session and never saves. Nothing installs or calls it: scripts/bench.py
times it next to the current paths and the Rust driver. Run it from the repository.
"""
import importlib.util
import json
import os
import re
import sys

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRIVE = os.path.join(CORE, "skills", "implement-spec", "scripts", "drive.py")
STAGE_GUARD = os.path.join(CORE, "hooks", "stage-guard.py")
LEVEL = re.compile(r"\*\*Current autonomy level: (\d+)\.\*\*")


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def settings_path(drive, main):
    try:
        path = drive.resolve.settings_file(main)
    except drive.resolve.Conflict as e:
        drive.fail(str(e))
    return path or drive.fail(f"no settings in {main}; run the setup-workflow skill")


def read_only_run(drive):
    class ReadOnlyRun(drive.Run):
        def __init__(self, repo, spec, session=None):
            if not re.fullmatch(r"[A-Za-z0-9._-]+", spec):
                drive.fail(f"'{spec}' is not a run name: use letters, digits, dot, dash or underscore")
            self.spec, self.repo, self.session = spec, repo, session
            common = drive.git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=repo).stdout.strip()
            self.main = os.path.dirname(common)
            path = settings_path(drive, self.main)
            with open(path) as f:
                self.settings = json.load(f)
            run_data = os.path.expanduser(self.setting("runData"))
            self.run_data = run_data if os.path.isabs(run_data) else os.path.join(self.main, run_data)
            self.runs = os.path.join(self.run_data, "runs")
            self.state_path = self.file("state.json")
            self.state = None

        def setting(self, key, default=None):
            value = self.settings
            for part in key.split("."):
                value = value.get(part) if isinstance(value, dict) else None
            if value is None:
                if default is None:
                    drive.fail(f"no {key} in the project settings")
                return default
            return value if isinstance(value, str) else json.dumps(value)

        def level(self):
            path = os.path.join(self.run_data, "grades.md")
            if not os.path.exists(path):
                return 0
            with open(path) as f:
                m = LEVEL.search(f.read())
            if not m:
                drive.fail(f"{path} has no '**Current autonomy level: N.**' line")
            return int(m.group(1))

        def load(self):
            if not os.path.exists(self.state_path):
                drive.fail(f"no run {self.spec}: run `drive.py start {self.spec}` first")
            with open(self.state_path) as f:
                self.state = json.load(f)
            session = self.session
            if session and session not in self.state["sessions"]:
                self.state["sessions"].append(session)
            return self.state

        def save(self):
            pass

    return ReadOnlyRun


def pre_tool():
    guard = load_module("stage_guard", STAGE_GUARD)
    try:
        guard.main()
    except SystemExit:
        pass


def main(argv):
    if argv[:1] == ["pre-tool"] and len(argv) == 1:
        pre_tool()
        return
    if len(argv) != 2 or argv[0] not in ("status", "next"):
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    drive = load_module("drive", DRIVE)
    run = read_only_run(drive)(".", argv[1], drive.resolve.session_id())
    (drive.cmd_status if argv[0] == "status" else drive.cmd_next)(run)


if __name__ == "__main__":
    main(sys.argv[1:])
