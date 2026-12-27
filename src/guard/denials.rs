use super::{log, marker};
use serde_json::{json, Value};
use std::fs::{self, File};
use std::io::Write as _;

pub fn denied(session: Option<&str>, guard: &str, rule: Option<&str>, lifted: bool) {
    write(session, guard, rule, false, lifted);
}

pub fn failed(session: Option<&str>, guard: &str) {
    write(session, guard, None, true, false);
}

fn run_of(session: &str) -> Option<Value> {
    if !session.chars().all(crate::runs::in_run_name) {
        return None;
    }
    marker::saved(session)
        .remove("run")
        .filter(Value::is_string)
}

fn write(session: Option<&str>, guard: &str, rule: Option<&str>, failed: bool, lifted: bool) {
    let run = session.and_then(run_of);
    let line = json!({"time": log::now(), "guard": guard, "rule": rule, "run": run,
                      "session": session, "failed": failed, "lifted": lifted});
    let _ = append(&format!("{line}\n"));
}

fn append(line: &str) -> std::io::Result<()> {
    let path = marker::overrides_log().with_file_name("denials.jsonl");
    if let Some(folder) = path.parent() {
        fs::create_dir_all(folder)?;
    }
    let mut file = File::options().append(true).create(true).open(path)?;
    file.write_all(line.as_bytes())
}
