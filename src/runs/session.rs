use super::{in_run_name, lock, replace};
use crate::repo::claude_home;
use serde_json::{json, Map, Value};
use std::path::Path;
use std::{env, fs};

const VARIABLES: [&str; 2] = ["JIG_SESSION_ID", "CLAUDE_CODE_SESSION_ID"];

pub fn calling() -> Result<Option<String>, String> {
    let set = |name: &&'static str| Some((*name, env::var(name).ok().filter(|id| !id.is_empty())?));
    match VARIABLES.iter().find_map(set) {
        Some((name, id)) if !id.chars().all(in_run_name) => Err(format!(
            "{name} is '{id}', not a session id: use letters, digits, dot, dash or underscore"
        )),
        found => Ok(found.map(|(_, id)| id)),
    }
}

fn mark_in(folder: &Path, session: &str, state_file: &Path) -> Result<(), String> {
    let failed = |e| format!("can't mark session {session} as in the run: {e}");
    fs::create_dir_all(folder).map_err(failed)?;
    let _held = lock(folder, &format!("{session}.json.lock"))?;
    let path = folder.join(format!("{session}.json"));
    let saved = fs::read_to_string(&path).ok();
    let mut marker: Map<String, Value> = saved
        .and_then(|text| serde_json::from_str(&text).ok())
        .unwrap_or_default();
    let run = fs::canonicalize(state_file).map_err(failed)?;
    marker.insert("run".to_string(), json!(run.to_string_lossy()));
    replace(&path, json!(marker).to_string()).map_err(failed)
}

pub fn join(state: &mut Value, state_file: &Path) -> Result<(), String> {
    let Some(session) = calling()? else {
        return Ok(());
    };
    mark_in(&claude_home().join("run-sessions"), &session, state_file)?;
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

#[cfg(test)]
mod tests {
    use super::*;
    use crate::repo::testing::scratch;
    use std::sync::mpsc;
    use std::thread;
    use std::time::Duration;

    #[test]
    fn a_session_is_not_marked_while_another_writer_holds_the_markers_lock() {
        let folder = scratch("marker-lock");
        let state_file = folder.join("7-implement.json");
        fs::write(&state_file, "{}").unwrap();
        let held = lock(&folder, "s1.json.lock").unwrap();
        let (done, waited) = mpsc::channel();
        let writer = thread::spawn({
            let folder = folder.clone();
            move || done.send(mark_in(&folder, "s1", &state_file)).unwrap()
        });
        assert!(waited.recv_timeout(Duration::from_millis(500)).is_err());
        assert!(!folder.join("s1.json").exists());
        drop(held);
        writer.join().unwrap();
        assert_eq!(waited.recv().unwrap(), Ok(()));
        assert!(fs::read_to_string(folder.join("s1.json"))
            .unwrap()
            .contains("7-implement.json"));
    }
}
