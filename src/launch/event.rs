use serde_json::{json, Value};
use std::io::Write as _;

const VERSION: u32 = 1;

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Action {
    Command,
    Edit,
    Other,
    Question,
}

#[derive(Debug, Clone, PartialEq)]
pub enum Event {
    Launched(&'static str),
    Session(String),
    Message(String),
    Action(Action, String),
    Heard(String),
    Finished(String),
    Failed(String),
}

impl Event {
    pub fn body(&self) -> Value {
        match self {
            Event::Launched(host) => json!({"event": "launched", "host": host}),
            Event::Session(id) => json!({"event": "session", "session": id}),
            Event::Message(text) => json!({"event": "message", "text": text}),
            Event::Action(action, detail) => {
                let kind = match action {
                    Action::Command => "command",
                    Action::Edit => "edit",
                    Action::Other => "other",
                    Action::Question => "question",
                };
                json!({"event": "action", "kind": kind, "detail": detail})
            }
            Event::Heard(text) => json!({"event": "heard", "text": text}),
            Event::Finished(result) => json!({"event": "finished", "result": result}),
            Event::Failed(reason) => json!({"event": "failed", "reason": reason}),
        }
    }

    pub fn deliver(&self, launch: &str) -> bool {
        let mut line = json!({"version": VERSION, "launch": launch});
        if let (Some(line), Value::Object(body)) = (line.as_object_mut(), self.body()) {
            line.extend(body);
        }
        let mut out = std::io::stdout();
        writeln!(out, "{line}").and_then(|()| out.flush()).is_ok()
    }
}
