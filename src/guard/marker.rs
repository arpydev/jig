use super::{log, Fault};
use crate::json;
use crate::runs::{edit_marker, marker_folder};
use serde_json::{json, Map, Value};
use std::fmt::Write as _;
use std::fs::{self, File};
use std::io::Write as _;
use std::path::PathBuf;

const REPEAT_AT: usize = 2;

pub fn path(session: &str) -> PathBuf {
    marker_folder().join(format!("{session}.json"))
}

pub(super) fn saved(session: &str) -> Map<String, Value> {
    let text = fs::read_to_string(path(session)).unwrap_or_default();
    match json::read(&text) {
        Ok(Value::Object(marker)) => marker,
        _ => Map::new(),
    }
}

pub fn update(session: &str, change: impl FnOnce(&mut Map<String, Value>)) -> Result<(), Fault> {
    let failed = || Fault::new("IoError", "write-marker");
    edit_marker(&marker_folder(), session, change).map_err(|_| failed())
}

fn waiting(marker: &Map<String, Value>, guard: &str) -> Option<usize> {
    let overrides = marker.get("overrides")?.as_array()?;
    overrides.iter().position(|entry| entry["guard"] == guard)
}

fn spend(session: &str, guard: &str) -> Result<Option<Value>, Fault> {
    if waiting(&saved(session), guard).is_none() {
        return Ok(None);
    }
    let mut spent = None;
    update(session, |marker| {
        if let Some(place) = waiting(marker, guard) {
            spent = marker
                .get_mut("overrides")
                .and_then(Value::as_array_mut)
                .map(|all| all.remove(place));
        }
    })?;
    Ok(spent)
}

pub(super) fn overrides_log() -> PathBuf {
    let set = std::env::var_os("JIG_OVERRIDES_LOG").filter(|path| !path.is_empty());
    set.map_or_else(
        || {
            let home = std::env::var_os("HOME").unwrap_or_default();
            PathBuf::from(home).join(".jig/runs/overrides.jsonl")
        },
        PathBuf::from,
    )
}

fn command_of(event: &Value) -> String {
    let input = &event["tool_input"];
    let given = [&input["command"], &input["file_path"], &event["tool_name"]];
    let command = given
        .iter()
        .find_map(|value| value.as_str().filter(|text| !text.is_empty()));
    command.unwrap_or_default().chars().take(300).collect()
}

fn record(entry: &Value) -> std::io::Result<()> {
    let path = overrides_log();
    if let Some(folder) = path.parent() {
        fs::create_dir_all(folder)?;
    }
    let mut file = File::options().append(true).create(true).open(path)?;
    writeln!(file, "{entry}")
}

pub fn typed(
    session: &str,
    guard: &str,
    rule: &str,
    command: &str,
) -> Result<Option<String>, Fault> {
    if session.is_empty() || !session.chars().all(crate::runs::in_run_name) {
        return Ok(None);
    }
    let Some(spent) = spend(session, guard)? else {
        return Ok(None);
    };
    let reason = spent["reason"].as_str().filter(|reason| !reason.is_empty());
    let reason = reason.unwrap_or("(no reason given)");
    let entry = json!({"guard": guard, "rule": rule, "command": command, "date": log::now(),
                       "reason": reason, "session": session});
    record(&entry).map_err(|_| Fault::new("IoError", "log-override"))?;
    Ok(Some(reason.to_string()))
}

pub fn lifted(event: &Value, guard: &str, rule: &str) -> Result<bool, Fault> {
    let session = event["session_id"].as_str().unwrap_or_default();
    Ok(typed(session, guard, rule, &command_of(event))?.is_some())
}

fn uses(guard: &str, rule: &str) -> usize {
    let text = fs::read_to_string(overrides_log()).unwrap_or_default();
    let lines = text.lines().filter(|line| !line.trim().is_empty());
    let entries: Result<Vec<Value>, _> = lines.map(serde_json::from_str).collect();
    let used = |entry: &&Value| entry["guard"] == guard && entry["rule"] == rule;
    entries.unwrap_or_default().iter().filter(used).count()
}

pub fn note(guard: &str, rule: &str) -> String {
    let mut text = format!(" If this rule is wrong here, ask the developer to type `override {guard} <reason>` in their next message; it lifts this deny once and logs the reason. Never write it in a brief or message yourself.");
    let count = uses(guard, rule);
    if count >= REPEAT_AT {
        let _ = write!(text, " This rule ({guard}: {rule}) has been overridden {count} times already: say so, it may need changing.");
    }
    text
}
