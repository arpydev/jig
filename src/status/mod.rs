mod autonomy;
mod list;
mod sessions;
mod spec;
mod state;
mod ticket;

use crate::cli::{Command, Failure, Outcome};
use crate::repo::Settings;
use crate::runs::{self, Kind};
use crate::schedule;
pub use list::{listing, run_state, COMMAND as RUNS};
use serde_json::{Map, Value};
pub use sessions::{tree, Node};
pub use state::{finished_at, live_sessions};
use std::fmt::Write as _;
use std::path::{Path, PathBuf};
pub use ticket::checkpoint_after;

const SCHEMA_VERSION: u32 = 1;
const FACTS: [(&str, &str); 3] = [
    ("settings", "Settings used"),
    ("startCommit", "Start commit"),
    ("endCommit", "End commit"),
];

pub const COMMAND: Command = Command {
    name: "status",
    args: "<run> [--json] [--spec]",
    about: "Shows a run without joining it or writing anything; --spec reads only a spec run of that name.",
    run: command,
};

pub const NEXT: Command = Command {
    name: "next",
    args: "<run>",
    about: "Shows what a spec run can start now, or what it waits on, writing nothing.",
    run: next,
};

pub struct Status {
    run: String,
    kind: Kind,
    state: Value,
    level: u32,
    implementers: usize,
    runs: PathBuf,
    main: PathBuf,
}

impl Status {
    pub fn read(cwd: &Path, run: &str, spec_only: bool) -> Result<Status, String> {
        let settings = Settings::load(cwd)?;
        let runs = settings.runs()?;
        let (kind, state) = if spec_only {
            (Kind::Spec, runs::spec(&runs, run)?)
        } else {
            runs::find(&runs, run)?
        };
        Ok(Status {
            run: run.to_string(),
            kind,
            state,
            level: autonomy::level(&settings.run_data()?.join("grades.md"))?,
            implementers: settings.implementers(),
            runs,
            main: settings.main,
        })
    }

    fn fact(&self, key: &str) -> Value {
        let saved = |key: &str| self.state.get(key).filter(|value| !value.is_null());
        let base = || {
            let applies = key == "startCommit" && matches!(self.kind, Kind::Spec);
            saved("baseCommit").filter(|_| applies)
        };
        let found = saved(key).or_else(base);
        found.cloned().unwrap_or_else(|| "not recorded".into())
    }

    pub fn text(&self) -> String {
        let mut out = match self.kind {
            Kind::Spec => spec::text(self),
            Kind::Ticket => ticket::text(self),
        };
        for (key, label) in FACTS {
            let fact = self.fact(key);
            let shown = fact
                .as_str()
                .map_or_else(|| fact.to_string(), str::to_string);
            let _ = writeln!(out, "{label}: {shown}");
        }
        out
    }

    pub fn json(&self) -> Value {
        let details = match self.kind {
            Kind::Spec => spec::json(self),
            Kind::Ticket => ticket::json(self),
        };
        let mut out = Map::new();
        out.insert("schemaVersion".to_string(), SCHEMA_VERSION.into());
        out.insert("run".to_string(), self.run.clone().into());
        out.insert("autonomyLevel".to_string(), self.level.into());
        if let Value::Object(details) = details {
            out.extend(details);
        }
        for (key, _) in FACTS {
            out.insert(key.to_string(), self.fact(key));
        }
        Value::Object(out)
    }
}

fn command(cwd: &Path, args: &[String]) -> Outcome {
    let (flags, runs): (Vec<&str>, Vec<&str>) = args
        .iter()
        .map(String::as_str)
        .partition(|a| a.starts_with("--"));
    let [run] = runs[..] else {
        return Err(Failure::Usage);
    };
    if !flags.iter().all(|f| ["--json", "--spec"].contains(f)) {
        return Err(Failure::Usage);
    }
    let status = Status::read(cwd, run, flags.contains(&"--spec"))?;
    Ok(if flags.contains(&"--json") {
        format!("{:#}\n", status.json())
    } else {
        status.text()
    })
}

fn next(cwd: &Path, args: &[String]) -> Outcome {
    let [run] = args else {
        return Err(Failure::Usage);
    };
    let settings = Settings::load(cwd)?;
    let state = runs::spec(&settings.runs()?, run)?;
    Ok(schedule::next_output(run, &state, settings.implementers()))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::repo::testing::scratch;
    use serde_json::json;
    use std::fs;

    fn repo(file: &str, state: &str) -> PathBuf {
        let root = scratch("a status");
        fs::create_dir_all(root.join(".git")).unwrap();
        fs::create_dir_all(root.join(".jig/data/runs")).unwrap();
        fs::write(
            root.join(".jig/workflow.json"),
            r#"{"runData": ".jig/data", "implementers": 2}"#,
        )
        .unwrap();
        fs::write(root.join(".jig/data/runs").join(file), state).unwrap();
        root
    }

    #[test]
    fn a_spec_run_is_read_with_its_level_and_implementer_limit() {
        let state = include_str!("../../tests/fixtures/bench/state-bench10.json");
        let root = repo("b-state.json", state);
        fs::write(
            root.join(".jig/data/grades.md"),
            "**Current autonomy level: 1.**\n",
        )
        .unwrap();
        let shown = Status::read(&root, "b", false).unwrap().json();
        assert_eq!(shown["kind"], "spec");
        assert_eq!(shown["autonomyLevel"], 1);
        assert_eq!(shown["approvals"], json!([]));
        assert_eq!(
            shown["next"],
            json!([
                {"action": "wait", "ticket": "3"},
                {"action": "merge", "ticket": "4"},
                {"action": "fix", "ticket": "5"},
                {"action": "resolve-conflict", "ticket": "6"},
            ])
        );
    }

    #[test]
    fn a_ticket_run_is_read_without_a_host_or_a_ledger() {
        let state = include_str!("../../tests/fixtures/bench/implement-over.json");
        let shown = Status::read(&repo("7-implement.json", state), "7", false).unwrap();
        assert_eq!(
            shown.json()["next"],
            json!([{"action": "start-session", "phase": "verify"}])
        );
        assert!(shown.text().contains("Host: not recorded\n"));
    }
}
