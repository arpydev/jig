use super::{autonomy::waits, Status};
use crate::runs::PHASES;
use serde_json::{json, Value};
use std::fmt::Write;
use std::path::PathBuf;

fn stage(phase: &str) -> &'static str {
    match phase {
        "grill" | "plan" => "A",
        "build" => "B",
        "deploy" | "verify" => "C",
        _ => "D",
    }
}

fn checkpoint_after(phase: &str) -> Option<&'static str> {
    match phase {
        "grill" => Some("grill"),
        "plan" => Some("plan"),
        "build" | "verify" => Some("layer"),
        "review" => Some("outward"),
        _ => None,
    }
}

fn lists(state: &Value, key: &str, session: &Value) -> bool {
    state[key].as_array().is_some_and(|a| a.contains(session))
}

struct View<'a> {
    status: &'a Status,
    phase: &'a str,
    finished: Option<&'a str>,
}

impl<'a> View<'a> {
    fn new(status: &'a Status) -> Self {
        View {
            status,
            phase: status.state["phase"].as_str().unwrap_or_default(),
            finished: status.state["finished"].as_str(),
        }
    }

    fn phases(&self) -> Vec<(&'static str, &'static str)> {
        let current = PHASES.iter().position(|p| *p == self.phase);
        let state = |at: usize| {
            if self.finished.is_some() || Some(at) < current {
                "done"
            } else if Some(at) == current {
                "current"
            } else {
                "pending"
            }
        };
        let named = PHASES.iter().enumerate();
        named.map(|(i, phase)| (*phase, state(i))).collect()
    }

    fn approval(&self) -> Option<&'static str> {
        checkpoint_after(self.phase)
            .filter(|c| self.finished.is_none() && waits(c, self.status.level))
    }

    fn next(&self) -> Option<&'static str> {
        let state = &self.status.state;
        let open = |s: &Value| !lists(state, "ended_sessions", s) || lists(state, "stay", s);
        let live = state["sessions"]
            .as_array()
            .is_some_and(|a| a.iter().any(open));
        match self.finished {
            Some(_) => None,
            None if live => Some("continue"),
            None => Some("start-session"),
        }
    }

    fn record(&self, name: &str) -> PathBuf {
        self.status.runs.join(format!("{}{name}", self.status.run))
    }

    fn headline(&self) -> String {
        let owner = &self.status.state["owner"];
        let doing = self.finished.map_or_else(
            || format!("{} phase (stage {})", self.phase, stage(self.phase)),
            |date| format!("finished on {date}"),
        );
        let place = match (owner["branch"].as_str(), owner["worktree"].as_str()) {
            (Some(branch), Some(worktree)) => format!("branch {branch} (worktree {worktree})"),
            _ => "no branch recorded yet".to_string(),
        };
        format!(
            "Run {}: {doing}, {place}, autonomy level {}\n",
            self.status.run, self.status.level
        )
    }

    fn host_line(&self) -> String {
        let state = &self.status.state;
        let host = state["owner"]["host"].as_str().unwrap_or("not recorded");
        match state["next_host"].as_str() {
            Some(next) if next != host => format!("Host: {host}, next {next}\n"),
            _ => format!("Host: {host}\n"),
        }
    }

    fn next_lines(&self) -> String {
        let mut out = String::new();
        if let Some(checkpoint) = self.approval() {
            let _ = writeln!(
                out,
                "Waiting for the developer: the {checkpoint} checkpoint"
            );
        }
        match self.next() {
            Some("continue") => {
                let _ = writeln!(out, "Next: carry on with the {} phase", self.phase);
            }
            Some(_) => {
                let _ = writeln!(
                    out,
                    "Next: start a fresh session for the {} phase: `python3 {} start {}`",
                    self.phase,
                    crate::repo::script("implement", "stage.py"),
                    self.status.run
                );
            }
            None => {}
        }
        if out.is_empty() {
            out
        } else {
            format!("\n{out}")
        }
    }
}

pub fn text(status: &Status) -> String {
    let view = View::new(status);
    let mut out = view.headline() + &view.host_line() + "\nPhases:\n";
    for (phase, state) in view.phases() {
        let _ = writeln!(out, "  [{state}] {phase}");
    }
    out += &view.next_lines();
    let _ = writeln!(
        out,
        "\nRecords: {}, friction log {}",
        view.record("-handoff.md").display(),
        view.record(".md").display()
    );
    out
}

pub fn json(status: &Status) -> Value {
    let view = View::new(status);
    let owner = &status.state["owner"];
    let phases = view.phases().into_iter();
    json!({
        "kind": "ticket",
        "branch": owner["branch"],
        "worktree": owner["worktree"],
        "phase": view.phase,
        "stage": stage(view.phase),
        "host": owner["host"],
        "nextHost": status.state["next_host"],
        "finished": view.finished,
        "phases": phases.map(|(id, state)| json!({"id": id, "state": state})).collect::<Vec<_>>(),
        "approvals": view.approval().iter().map(|c| json!({"checkpoint": c})).collect::<Vec<_>>(),
        "next": view.next().iter().map(|a| json!({"action": a, "phase": view.phase})).collect::<Vec<_>>(),
        "records": {
            "handoff": view.record("-handoff.md"),
            "frictionLog": view.record(".md"),
        },
    })
}
