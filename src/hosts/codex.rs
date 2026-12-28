use crate::events::Batch;
use crate::launch::{Action, Event, Host, Launch, Mode, Reader};
use serde_json::Value;
use std::collections::BTreeSet;
use std::fs::{self, File};
use std::io::{BufRead as _, BufReader};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::SystemTime;

const UNATTENDED: [&str; 5] = [
    "--json",
    "-c",
    r#"sandbox_mode="read-only""#,
    "-c",
    r#"approval_policy="never""#,
];

pub struct Codex;

#[derive(Default)]
struct Stream {
    said: String,
}

impl Stream {
    fn item(&mut self, item: &Value, started: bool) -> Option<Event> {
        let text = |value: &Value| value.as_str().unwrap_or_default().to_string();
        match (item["type"].as_str()?, started) {
            ("agent_message", false) => {
                self.said = text(&item["text"]);
                Some(Event::Message(self.said.clone()))
            }
            ("command_execution", true) => {
                Some(Event::Action(Action::Command, text(&item["command"])))
            }
            ("command_execution" | "tool_call" | "reasoning" | "error" | "todo_list", _)
            | (_, true) => None,
            (kind, false) => Some(Event::Action(Action::Other, kind.to_string())),
        }
    }

    fn read(&mut self, line: &str) -> Option<Event> {
        let row: Value = serde_json::from_str(line).ok()?;
        match row["type"].as_str()? {
            "thread.started" => Some(Event::Session(row["thread_id"].as_str()?.to_string())),
            "item.started" => self.item(&row["item"], true),
            "item.completed" => self.item(&row["item"], false),
            "turn.completed" => Some(Event::Finished(std::mem::take(&mut self.said))),
            "turn.failed" => {
                let reason = row["error"]["message"].as_str();
                let reason = reason.unwrap_or("the turn failed with no reason given");
                Some(Event::Failed(reason.to_string()))
            }
            _ => None,
        }
    }
}

fn saved_since(folder: &Path, start: SystemTime, found: &mut Vec<PathBuf>) {
    for entry in fs::read_dir(folder).into_iter().flatten().flatten() {
        let path = entry.path();
        if path.is_dir() {
            saved_since(&path, start, found);
        } else if entry
            .metadata()
            .and_then(|file| file.modified())
            .is_ok_and(|time| time >= start)
        {
            found.push(path);
        }
    }
}

fn opens_with(row: &Value, marker: &str) -> bool {
    let message = &row["payload"];
    row["type"] == "response_item"
        && message["role"] == "user"
        && message["content"][0]["text"]
            .as_str()
            .is_some_and(|text| text.lines().next() == Some(marker))
}

fn session_opened_by(path: &Path, marker: &str) -> Option<String> {
    let mut lines = BufReader::new(File::open(path).ok()?)
        .lines()
        .map_while(Result::ok);
    let meta: Value = serde_json::from_str(&lines.next()?).ok()?;
    let ours = |line: String| {
        line.contains(marker)
            && serde_json::from_str(&line).is_ok_and(|row| opens_with(&row, marker))
    };
    (meta["type"] == "session_meta" && meta["payload"]["source"].is_string() && lines.any(ours))
        .then(|| meta["payload"]["id"].as_str().map(ToString::to_string))?
}

impl Host for Codex {
    fn name(&self) -> &'static str {
        "codex"
    }

    fn session_variable(&self) -> &'static str {
        "CODEX_THREAD_ID"
    }

    fn start(&self, launch: &Launch) -> Command {
        let mut command = Command::new("codex");
        match launch.ask.mode {
            Mode::Interactive => command.args(["--", &launch.prompt()]),
            _ => command.arg("exec").args(UNATTENDED).arg("-"),
        };
        command
    }

    fn works_in_background(&self) -> bool {
        false
    }

    fn resume(&self, launch: &Launch, session: &str, say: Option<&str>) -> Command {
        let mut command = Command::new("codex");
        match launch.ask.mode {
            Mode::Interactive => command.args(["resume", session]),
            _ => command
                .args(["exec", "resume"])
                .args(UNATTENDED)
                .args([session, "-"]),
        };
        if let Some(say) = say {
            command.args(["--", say]);
        }
        command
    }

    fn sessions(&self, launch: &Launch) -> Result<Vec<String>, String> {
        let mut files = Vec::new();
        let sessions = super::home("CODEX_HOME", ".codex").join("sessions");
        saved_since(&sessions, launch.started, &mut files);
        let ids: BTreeSet<String> = files
            .iter()
            .filter_map(|path| session_opened_by(path, &launch.marker()))
            .collect();
        Ok(ids.into_iter().collect())
    }

    fn reader(&self) -> Reader {
        let mut stream = Stream::default();
        Box::new(move |line| stream.read(line).into_iter().collect())
    }

    fn events(&self, session: &str, _: &dyn Fn(&str) -> u64) -> Vec<Batch> {
        let reason = "Codex transcripts aren't read yet";
        vec![Batch::unreadable(session, None, reason)]
    }
}
