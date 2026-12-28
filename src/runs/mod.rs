mod agents;
mod session;
mod store;

use crate::json;
use serde_json::{Map, Value};
pub use session::calling as calling_session;
pub use session::{edit_marker, marker_folder};
use std::fs;
use std::io::ErrorKind;
use std::path::Path;
use std::time::SystemTime;
pub use store::{lock, replace, Locked};

const FORMAT: u64 = 1;
const STATUSES: [&str; 7] = [
    "pending", "running", "issues", "pass", "conflict", "blocked", "merged",
];
pub const PHASES: [&str; 7] = [
    "grill", "plan", "build", "deploy", "verify", "review", "retro",
];

pub fn stage_of(phase: &str) -> &'static str {
    match phase {
        "grill" | "plan" => "A",
        "build" => "B",
        "deploy" | "verify" => "C",
        _ => "D",
    }
}

pub fn place_of(phase: &str) -> usize {
    let found = PHASES.iter().position(|known| *known == phase);
    found.unwrap_or(0)
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Kind {
    Spec,
    Ticket,
}

impl Kind {
    fn file(self, name: &str) -> String {
        match self {
            Kind::Spec => format!("{name}-state.json"),
            Kind::Ticket => format!("{name}-implement.json"),
        }
    }

    fn problem(self, state: &Value) -> Option<String> {
        match self {
            Kind::Spec => spec_problem(state),
            Kind::Ticket => ticket_problem(state),
        }
    }
}

fn check_format(state: &Value) -> Result<(), String> {
    if !state.is_object() {
        return Err("is not a JSON object".to_string());
    }
    match state.get("version").map(Value::as_u64) {
        None | Some(Some(1..=FORMAT)) => Ok(()),
        Some(Some(newer)) if newer > FORMAT => Err(format!(
            "is in run format {newer}, and this jig reads up to format {FORMAT}; update jig"
        )),
        Some(_) => Err("has a version that isn't a whole number from 1".to_string()),
    }
}

fn known_blockers(ticket: &Value, all: &Map<String, Value>) -> bool {
    ticket["blockedBy"].as_array().is_some_and(|blockers| {
        blockers
            .iter()
            .all(|b| b.as_str().is_some_and(|b| all.contains_key(b)))
    })
}

fn spec_problem(state: &Value) -> Option<String> {
    let Some(tickets) = state["tickets"].as_object() else {
        return Some("has no tickets object".to_string());
    };
    let Some(steps) = state["steps"].as_object() else {
        return Some("has no steps object".to_string());
    };
    if let Some((step, _)) = steps.iter().find(|(_, s)| !s["state"].is_string()) {
        return Some(format!("has no state for step {step}"));
    }
    tickets.iter().find_map(|(id, t)| {
        let problem = if !t["title"].is_string() {
            "no title"
        } else if !t["status"].as_str().is_some_and(|s| STATUSES.contains(&s)) {
            "no status this jig knows"
        } else if !known_blockers(t, tickets) {
            "a blockedBy that isn't a list of this run's tickets"
        } else {
            return None;
        };
        Some(format!("has {problem} for ticket {id}"))
    })
}

fn ticket_problem(state: &Value) -> Option<String> {
    if !state["phase"].as_str().is_some_and(|p| PHASES.contains(&p)) {
        return Some("has no phase this jig knows".to_string());
    }
    if !state["sessions"].is_array() {
        return Some("has no sessions list".to_string());
    }
    let missing_or =
        |key: &str, fits: fn(&Value) -> bool| state[key].is_null() || fits(&state[key]);
    if !missing_or("criteria", Value::is_string) {
        return Some("has criteria that aren't text".to_string());
    }
    let lines = |value: &Value| {
        let items = value.as_array();
        items.is_some_and(|items| items.iter().all(Value::is_string))
    };
    (!missing_or("done", lines)).then(|| "has a done that isn't a list of text".to_string())
}

pub fn in_run_name(c: char) -> bool {
    c.is_ascii_alphanumeric() || "._-".contains(c)
}

fn check_name(name: &str) -> Result<(), String> {
    if !name.is_empty() && name.chars().all(in_run_name) {
        return Ok(());
    }
    Err(format!(
        "'{name}' is not a run name: use letters, digits, dot, dash or underscore"
    ))
}

fn read(runs: &Path, name: &str, kind: Kind) -> Result<Option<Value>, String> {
    let path = runs.join(kind.file(name));
    let text = match fs::read_to_string(&path) {
        Ok(text) => text,
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(None),
        Err(e) => return Err(format!("can't read {}: {e}", path.display())),
    };
    let state =
        json::read(&text).map_err(|e| format!("{} is not valid JSON: {e}", path.display()))?;
    check_format(&state)
        .and_then(|()| kind.problem(&state).map_or(Ok(()), Err))
        .map_err(|problem| format!("{} {problem}", path.display()))?;
    Ok(Some(state))
}

fn missing(runs: &Path, name: &str) -> String {
    format!("no run {name} in {}", runs.display())
}

pub struct Listed {
    pub name: String,
    pub kind: Kind,
    changed: SystemTime,
}

fn listed(file: &fs::DirEntry) -> Option<Listed> {
    let file_name = file.file_name().into_string().ok()?;
    [Kind::Spec, Kind::Ticket].into_iter().find_map(|kind| {
        let name = file_name.strip_suffix(&kind.file(""))?;
        check_name(name).ok()?;
        let changed = file.metadata().and_then(|m| m.modified());
        Some(Listed {
            name: name.to_string(),
            kind,
            changed: changed.unwrap_or(SystemTime::UNIX_EPOCH),
        })
    })
}

pub fn list(runs: &Path) -> Result<Vec<Listed>, String> {
    let failed = |e| format!("can't read {}: {e}", runs.display());
    let files = match fs::read_dir(runs) {
        Ok(files) => files,
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(Vec::new()),
        Err(e) => return Err(failed(e)),
    };
    let mut found = Vec::new();
    for file in files {
        found.extend(listed(&file.map_err(failed)?));
    }
    found.sort_by(|a, b| b.changed.cmp(&a.changed).then_with(|| a.name.cmp(&b.name)));
    Ok(found)
}

pub fn spec(runs: &Path, name: &str) -> Result<Value, String> {
    check_name(name)?;
    read(runs, name, Kind::Spec)?.ok_or_else(|| missing(runs, name))
}

pub fn ticket(runs: &Path, name: &str) -> Result<Value, String> {
    check_name(name)?;
    read(runs, name, Kind::Ticket)?
        .ok_or_else(|| format!("no single-ticket run {name} in {}", runs.display()))
}

pub fn saved(runs: &Path, name: &str) -> Result<Option<(Kind, Value)>, String> {
    check_name(name)?;
    let exists = |kind: &Kind| runs.join(kind.file(name)).exists();
    if [Kind::Spec, Kind::Ticket].iter().all(exists) {
        return Err(format!(
            "{name} is two runs in {}: {} and {}",
            runs.display(),
            Kind::Spec.file(name),
            Kind::Ticket.file(name)
        ));
    }
    first(runs, name)
}

pub fn find(runs: &Path, name: &str) -> Result<(Kind, Value), String> {
    saved(runs, name)?.ok_or_else(|| missing(runs, name))
}

fn first(runs: &Path, name: &str) -> Result<Option<(Kind, Value)>, String> {
    for kind in [Kind::Spec, Kind::Ticket] {
        if let Some(state) = read(runs, name, kind)? {
            return Ok(Some((kind, state)));
        }
    }
    Ok(None)
}

pub fn spec_first(runs: &Path, name: &str) -> Result<(Kind, Value), String> {
    check_name(name)?;
    first(runs, name)?.ok_or_else(|| missing(runs, name))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::repo::testing::scratch;
    use serde_json::json;

    fn found(file: &str, state: &Value) -> Result<(Kind, Value), String> {
        let runs = scratch("runs");
        fs::write(runs.join(file), state.to_string()).unwrap();
        find(&runs, "r")
    }

    #[test]
    fn a_run_is_found_by_its_state_file_whatever_its_kind() {
        let spec = json!({"tickets": {}, "steps": {}});
        let ticket = json!({"version": 1, "phase": "build", "sessions": []});
        assert_eq!(found("r-state.json", &spec), Ok((Kind::Spec, spec)));
        assert_eq!(
            found("r-implement.json", &ticket),
            Ok((Kind::Ticket, ticket))
        );
    }

    #[test]
    fn a_version_that_is_not_a_known_format_is_refused() {
        for (version, problem) in [
            (json!(2), "format 2"),
            (json!(0), "whole number"),
            (json!(1.5), "whole number"),
            (json!(null), "whole number"),
        ] {
            let state = json!({"version": version, "tickets": {}, "steps": {}});
            let message = found("r-state.json", &state).unwrap_err();
            assert!(message.contains(problem), "{message}");
        }
    }

    #[test]
    fn a_step_without_a_state_is_refused() {
        let state = json!({"tickets": {}, "steps": {"review": {}}});
        let message = found("r-state.json", &state).unwrap_err();
        assert!(message.contains("no state for step review"), "{message}");
    }

    #[test]
    fn a_file_that_cannot_be_read_is_not_called_missing() {
        let runs = scratch("unreadable");
        fs::create_dir(runs.join("r-state.json")).unwrap();
        for message in [find(&runs, "r").unwrap_err(), spec(&runs, "r").unwrap_err()] {
            assert!(message.starts_with("can't read"), "{message}");
        }
    }
}
