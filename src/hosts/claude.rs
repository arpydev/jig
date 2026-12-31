mod events;
mod guard;
mod reading;
mod rows;

use crate::events::Batch;
use crate::launch::{Action, Event, Host, Launch, Mode, Reader};
use crate::repo::quote;
use serde_json::{json, Value};
use std::fs;
use std::path::PathBuf;
use std::process::Command;

const UNATTENDED: [&str; 6] = [
    "-p",
    "--output-format",
    "stream-json",
    "--verbose",
    "--permission-prompts",
    "none",
];

const STREAMED_IN: [&str; 3] = ["--input-format", "stream-json", "--replay-user-messages"];

pub const SKILLS: (&str, &str) = ("claude", "needed to run Jig's skills in Claude Code");

pub struct Claude;

pub use guard::GUARDED;

fn projects() -> PathBuf {
    super::home("CLAUDE_CONFIG_DIR", ".claude").join("projects")
}

fn command(launch: &Launch) -> Command {
    let mut command = Command::new("claude");
    if launch.ask.mode != Mode::Interactive {
        command.args(UNATTENDED);
    }
    if launch.ask.mode == Mode::Background {
        command.args(STREAMED_IN);
    }
    if launch.ask.auto {
        command.args(["--permission-mode", "auto"]);
    }
    if let Some(model) = &launch.ask.model {
        command.args(["--model", model]);
    }
    if let Some(file) = &launch.turn_ended {
        let note = format!(": > {}", quote(&file.to_string_lossy()));
        let hook = json!({"hooks": [{"type": "command", "command": note}]});
        let settings = json!({"hooks": {"Stop": [hook]}});
        command.args(["--settings", &settings.to_string()]);
    }
    command
}

fn questions(input: &Value) -> String {
    let asked = input["questions"].as_array().into_iter().flatten();
    let texts = asked.filter_map(|question| question["question"].as_str());
    texts.collect::<Vec<_>>().join("\n")
}

fn action(block: &Value) -> Event {
    let input = &block["input"];
    let text = |value: &Value| value.as_str().unwrap_or_default().to_string();
    match block["name"].as_str().unwrap_or_default() {
        "Bash" => Event::Action(Action::Command, text(&input["command"])),
        "Edit" | "Write" => Event::Action(Action::Edit, text(&input["file_path"])),
        "AskUserQuestion" => Event::Action(Action::Question, questions(input)),
        name => Event::Action(Action::Other, name.to_string()),
    }
}

fn blocks(row: &Value) -> Vec<Event> {
    let blocks = row["message"]["content"].as_array().into_iter().flatten();
    blocks
        .filter_map(|block| match block["type"].as_str()? {
            "text" => Some(Event::Message(block["text"].as_str()?.to_string())),
            "tool_use" => Some(action(block)),
            _ => None,
        })
        .collect()
}

fn result(row: &Value) -> Event {
    let said = row["result"].as_str().map(ToString::to_string);
    if row["is_error"] == false && row["subtype"] == "success" {
        return Event::Finished(said.unwrap_or_default());
    }
    let kind = row["subtype"].as_str().unwrap_or("unknown error");
    Event::Failed(said.unwrap_or_else(|| format!("the session stopped: {kind}")))
}

fn repeated(row: &Value) -> Option<Event> {
    if row["isReplay"] != true {
        return None;
    }
    let content = &row["message"]["content"];
    let block = content.as_array().and_then(|blocks| blocks.first());
    let text = content
        .as_str()
        .or_else(|| block.and_then(|b| b["text"].as_str()));
    text.map(|text| Event::Heard(text.to_string()))
}

fn read(line: &str) -> Vec<Event> {
    let row: Value = serde_json::from_str(line).unwrap_or_default();
    if !row["parent_tool_use_id"].is_null() {
        return Vec::new();
    }
    match (row["type"].as_str(), row["subtype"].as_str()) {
        (Some("system"), Some("init")) => {
            let id = row["session_id"].as_str().map(ToString::to_string);
            id.map(Event::Session).into_iter().collect()
        }
        (Some("assistant"), _) => blocks(&row),
        (Some("user"), _) => repeated(&row).into_iter().collect(),
        (Some("result"), _) => vec![result(&row)],
        _ => Vec::new(),
    }
}

impl Host for Claude {
    fn name(&self) -> &'static str {
        "claude"
    }

    fn session_variable(&self) -> &'static str {
        "CLAUDE_CODE_SESSION_ID"
    }

    fn start(&self, launch: &Launch) -> Command {
        let mut command = command(launch);
        command.args(["--session-id", &launch.id]);
        if launch.ask.mode == Mode::Interactive {
            command.args(["--", &launch.prompt()]);
        }
        command
    }

    fn works_in_background(&self) -> bool {
        true
    }

    fn input_line(&self, launch: &Launch, text: &str) -> Option<String> {
        let row = json!({"type": "user", "message": {"role": "user", "content": text}});
        (launch.ask.mode == Mode::Background).then(|| row.to_string())
    }

    fn resume(&self, launch: &Launch, session: &str, say: Option<&str>) -> Command {
        let mut command = command(launch);
        command.args(["--resume", session]);
        if let Some(say) = say {
            command.args(["--", say]);
        }
        command
    }

    fn sessions(&self, launch: &Launch) -> Result<Vec<String>, String> {
        let file = format!("{}.jsonl", launch.id);
        let saved = fs::read_dir(projects())
            .into_iter()
            .flatten()
            .flatten()
            .any(|project| project.path().join(&file).is_file());
        Ok(saved.then(|| launch.id.clone()).into_iter().collect())
    }

    fn reader(&self) -> Reader {
        Box::new(read)
    }

    fn events(&self, session: &str, position: &dyn Fn(&str) -> u64) -> Vec<Batch> {
        events::read(&projects(), session, position)
    }
}
