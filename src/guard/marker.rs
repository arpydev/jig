use super::{log, Fault};
use crate::repo::claude_home;
use crate::runs::{lock, replace};
use serde_json::{json, Map, Value};
use std::fmt::Write as _;
use std::fs::{self, File};
use std::io::Write as _;
use std::path::PathBuf;

const REPEAT_AT: usize = 2;

fn folder() -> PathBuf {
    claude_home().join("run-sessions")
}

pub fn path(session: &str) -> PathBuf {
    folder().join(format!("{session}.json"))
}

fn saved(session: &str) -> Map<String, Value> {
    let text = fs::read_to_string(path(session)).unwrap_or_default();
    serde_json::from_str(&text).unwrap_or_default()
}

pub fn update(session: &str, change: impl FnOnce(&mut Map<String, Value>)) -> Result<(), Fault> {
    let failed = || Fault::new("IoError", "write-marker");
    fs::create_dir_all(folder()).map_err(|_| failed())?;
    let _held = lock(&folder(), &format!("{session}.json.lock")).map_err(|_| failed())?;
    let mut marker = saved(session);
    change(&mut marker);
    replace(&path(session), Value::Object(marker).to_string()).map_err(|_| failed())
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

fn overrides_log() -> PathBuf {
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

pub fn lifted(event: &Value, guard: &str, rule: &str) -> Result<bool, Fault> {
    let Some(session) = event["session_id"].as_str() else {
        return Ok(false);
    };
    if !session.chars().all(crate::runs::in_run_name) {
        return Ok(false);
    }
    let Some(spent) = spend(session, guard)? else {
        return Ok(false);
    };
    let reason = spent["reason"].as_str().filter(|reason| !reason.is_empty());
    let entry = json!({"guard": guard, "rule": rule, "command": command_of(event), "date": log::now(),
                       "reason": reason.unwrap_or("(no reason given)"), "session": session});
    record(&entry).map_err(|_| Fault::new("IoError", "log-override"))?;
    Ok(true)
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
