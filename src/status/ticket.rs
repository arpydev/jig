use super::{autonomy::waits, Status};
use crate::runs::{stage_of, PHASES};
use serde_json::{json, Value};
use std::fmt::Write;
use std::path::PathBuf;

pub fn checkpoint_after(phase: &str) -> Option<&'static str> {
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
            .filter(|c| self.next() == Some("continue") && waits(c, self.status.level))
    }

    fn reopened(&self) -> bool {
        let current = PHASES.iter().position(|p| *p == self.phase);
        let later = |ran: &Value| {
            let names = ran.as_array().into_iter().flatten();
            names
                .filter_map(|name| PHASES.iter().position(|p| name == p))
                .any(|at| Some(at) > current)
        };
        self.status.state["phases_of"]
            .as_object()
            .is_some_and(|all| all.values().any(later))
    }

    fn live(&self) -> bool {
        let state = &self.status.state;
        let sessions = state["sessions"].as_array().map_or(&[][..], Vec::as_slice);
        let reopened = self.reopened();
        sessions.iter().enumerate().any(|(at, session)| {
            let last = at + 1 == sessions.len();
            let ran = &state["phases_of"][session.as_str().unwrap_or_default()];
            let joined = ran.as_array().map_or(last, |names| {
                names.iter().any(|name| name == self.phase) && (last || !reopened)
            });
            lists(state, "stay", session) || joined && !lists(state, "ended_sessions", session)
        })
    }

    fn next(&self) -> Option<&'static str> {
        match self.finished {
            Some(_) => None,
            None if self.live() => Some("continue"),
            None => Some("start-session"),
        }
    }

    fn record(&self, name: &str) -> PathBuf {
        self.status.runs.join(format!("{}{name}", self.status.run))
    }

    fn headline(&self) -> String {
        let owner = &self.status.state["owner"];
        let doing = self.finished.map_or_else(
            || format!("{} phase (stage {})", self.phase, stage_of(self.phase)),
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
        let phase = self.phase;
        match self.next() {
            Some("continue") => {
                let end = self.approval().map_or_else(String::new, |checkpoint| {
                    format!(
                        ", which ends at the {checkpoint} checkpoint, for the developer's approval"
                    )
                });
                format!("\nNext: carry on with the {phase} phase{end}\n")
            }
            Some(_) => format!(
                "\nNext: start a fresh session for the {phase} phase: `python3 {} start {}`\n",
                crate::repo::script("implement", "stage.py"),
                self.status.run
            ),
            None => String::new(),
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
        "stage": stage_of(view.phase),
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
