use super::store::replace;
use crate::repo::claude_home;
use crate::runs::in_run_name;
use serde_json::{json, Map, Value};
use std::path::Path;
use std::{env, fs};

const VARIABLES: [&str; 2] = ["JIG_SESSION_ID", "CLAUDE_CODE_SESSION_ID"];

fn calling() -> Result<Option<String>, String> {
    let set = |name: &&'static str| Some((*name, env::var(name).ok().filter(|id| !id.is_empty())?));
    match VARIABLES.iter().find_map(set) {
        Some((name, id)) if !id.chars().all(in_run_name) => Err(format!(
            "{name} is '{id}', not a session id: use letters, digits, dot, dash or underscore"
        )),
        found => Ok(found.map(|(_, id)| id)),
    }
}

fn mark(session: &str, state_file: &Path) -> Result<(), String> {
    let failed = |e| format!("can't mark session {session} as in the run: {e}");
    let folder = claude_home().join("run-sessions");
    let path = folder.join(format!("{session}.json"));
    let saved = fs::read_to_string(&path).ok();
    let mut marker: Map<String, Value> = saved
        .and_then(|text| serde_json::from_str(&text).ok())
        .unwrap_or_default();
    let run = fs::canonicalize(state_file).map_err(failed)?;
    marker.insert("run".to_string(), json!(run.to_string_lossy()));
    fs::create_dir_all(&folder).map_err(failed)?;
    replace(&path, &json!(marker).to_string()).map_err(failed)
}

pub fn join(state: &mut Value, state_file: &Path) -> Result<(), String> {
    let Some(session) = calling()? else {
        return Ok(());
    };
    mark(&session, state_file)?;
    if !state["sessions"].is_array() {
        state["sessions"] = json!([]);
    }
    if let Some(sessions) = state["sessions"].as_array_mut() {
        if !sessions.iter().any(|known| *known == session) {
            sessions.push(json!(session));
        }
    }
    Ok(())
}
