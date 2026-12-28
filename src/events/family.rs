use super::log::Log;
use serde_json::Value;
use std::fs;

pub struct Member {
    pub session: String,
    pub parent: Option<String>,
    pub ended: bool,
}

fn member(session: String, text: &str) -> Member {
    let read = |line: &str| serde_json::from_str::<Value>(line).ok();
    let first = text.lines().find_map(read).unwrap_or_default();
    let rows = text.lines().rev().filter_map(read);
    let last = rows
        .into_iter()
        .find(|row| row["event"] != "started")
        .unwrap_or_default();
    Member {
        session,
        parent: first["parentSession"].as_str().map(str::to_string),
        ended: matches!(last["event"].as_str(), Some("finished" | "failed")),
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
