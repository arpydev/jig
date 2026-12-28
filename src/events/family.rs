use super::log::Log;
use serde_json::Value;
use std::fs;

pub struct Member {
    pub session: String,
    pub parent: Option<String>,
    pub started_by: Option<String>,
    pub ended: bool,
    pub asking: bool,
}

fn read(line: &str) -> Option<Value> {
    serde_json::from_str(line).ok()
}

fn rows_holding<'a>(text: &'a str, mark: &'a str) -> impl Iterator<Item = Value> + 'a {
    text.lines()
        .filter(move |line| line.contains(mark))
        .filter_map(read)
}

fn answered(text: &str, call: &Value) -> bool {
    let Some(call) = call.as_str() else {
        return true;
    };
    rows_holding(text, call).any(|row| row["event"] == "result" && row["call"] == call)
}

fn member(session: String, text: &str) -> Member {
    let first = text.lines().find_map(read).unwrap_or_default();
    let rows = text.lines().rev().filter_map(read);
    let last = rows
        .into_iter()
        .find(|row| row["event"] != "started")
        .unwrap_or_default();
    let started = rows_holding(text, r#""started""#).find(|row| row["event"] == "started");
    let asking = rows_holding(text, r#""question""#)
        .any(|row| row["kind"] == "question" && !answered(text, &row["call"]));
    Member {
        session,
        parent: first["parentSession"].as_str().map(str::to_string),
        started_by: started.and_then(|row| row["by"].as_str().map(str::to_string)),
        ended: matches!(last["event"].as_str(), Some("finished" | "failed")),
        asking,
    }
}

impl Log {
    pub fn members(&self) -> Result<Vec<Member>, String> {
        let sessions = self.sessions()?.into_iter();
        sessions
            .map(|session| {
                let path = self.file(&session);
                let bytes =
                    fs::read(&path).map_err(|e| format!("can't read {}: {e}", path.display()))?;
                Ok(member(session, &String::from_utf8_lossy(&bytes)))
            })
            .collect()
    }
}
