use crate::launch::{Action, Event, Host, Launch, Mode, Reader};
use serde_json::Value;
use std::fs;
use std::process::Command;

const UNATTENDED: [&str; 6] = [
    "-p",
    "--output-format",
    "stream-json",
    "--verbose",
    "--permission-prompts",
    "none",
];

pub const SKILLS: (&str, &str) = ("claude", "needed to run Jig's skills in Claude Code");

pub struct Claude;

fn command(mode: Mode) -> Command {
    let mut command = Command::new("claude");
    if mode == Mode::Unattended {
        command.args(UNATTENDED);
    }
    command
}

fn action(block: &Value) -> Event {
    let input = &block["input"];
    let text = |value: &Value| value.as_str().unwrap_or_default().to_string();
    match block["name"].as_str().unwrap_or_default() {
        "Bash" => Event::Action(Action::Command, text(&input["command"])),
        "Edit" | "Write" => Event::Action(Action::Edit, text(&input["file_path"])),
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
        let mut command = command(launch.ask.mode);
        command.args(["--session-id", &launch.id]);
        if launch.ask.mode == Mode::Interactive {
            command.args(["--", &launch.prompt()]);
        }
        command
    }

    fn resume(&self, mode: Mode, session: &str, say: Option<&str>) -> Command {
        let mut command = command(mode);
        command.args(["--resume", session]);
        if let Some(say) = say {
            command.args(["--", say]);
        }
        command
    }

    fn sessions(&self, launch: &Launch) -> Result<Vec<String>, String> {
        let projects = super::home("CLAUDE_CONFIG_DIR", ".claude").join("projects");
        let file = format!("{}.jsonl", launch.id);
        let saved = fs::read_dir(projects)
            .into_iter()
            .flatten()
            .flatten()
            .any(|project| project.path().join(&file).is_file());
        Ok(saved.then(|| launch.id.clone()).into_iter().collect())
    }

    fn reader(&self) -> Reader {
        Box::new(read)
    }
}
