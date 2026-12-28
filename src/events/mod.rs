mod command;
mod copy;
mod family;
mod log;
mod print;
mod secrets;
#[cfg(test)]
mod tests;

use crate::guard;
use crate::launch::Action;
pub use command::{command, ABOUT, ARGS};
pub use copy::copy;
pub use family::Member;
pub use log::Log;
use serde_json::{json, Value};

const CAP: usize = 16_000;

#[derive(Debug, Clone)]
pub enum Body {
    Message(String),
    Action {
        call: String,
        kind: Action,
        detail: String,
    },
    Result {
        call: String,
        failed: bool,
        text: String,
    },
    Gap(String),
    Missing(String),
    Finished,
    Failed(String),
}

#[derive(Debug, Clone)]
pub struct Event {
    pub id: String,
    pub time: String,
    pub body: Body,
}

pub struct Batch {
    pub session: String,
    pub parent: Option<String>,
    pub events: Vec<Event>,
    pub position: u64,
}

impl Batch {
    pub fn unreadable(session: &str, parent: Option<String>, reason: &str) -> Batch {
        let gap = Event {
            id: format!("gap:{session}:missing"),
            time: guard::now(),
            body: Body::Missing(reason.to_string()),
        };
        Batch {
            session: session.to_string(),
            parent,
            events: vec![gap],
            position: 0,
        }
    }
}

fn capped(text: String) -> (String, usize) {
    let length = text.chars().count();
    if length <= CAP {
        return (text, length);
    }
    let start = text.chars().take(CAP / 2);
    let end = text.chars().skip(length - CAP / 2);
    (start.chain(end).collect(), length)
}

fn marked(detail: String) -> String {
    let (kept, length) = capped(detail);
    if length <= CAP {
        return kept;
    }
    let start: String = kept.chars().take(CAP / 2).collect();
    let end: String = kept.chars().skip(CAP / 2).collect();
    format!("{start}\n[shortened]\n{end}")
}

fn action(call: &str, kind: Action, detail: &str) -> Value {
    let detail = secrets::removed(detail);
    let detail = match kind {
        Action::Other => marked(detail),
        _ => detail,
    };
    let kind = match kind {
        Action::Command => "command",
        Action::Edit => "edit",
        Action::Other => "other",
    };
    json!({"event": "action", "call": call, "kind": kind, "detail": detail})
}

fn result(call: &str, failed: bool, text: &str) -> Value {
    let (kept, length) = capped(secrets::removed(text));
    let shortened = length > CAP;
    json!({"event": "result", "call": call, "failed": failed, "text": kept,
        "shortened": shortened, "length": length})
}

impl Body {
    fn fields(&self) -> Value {
        match self {
            Body::Message(text) => json!({"event": "message", "text": secrets::removed(text)}),
            Body::Action { call, kind, detail } => action(call, *kind, detail),
            Body::Result { call, failed, text } => result(call, *failed, text),
            Body::Gap(reason) | Body::Missing(reason) => json!({"event": "gap", "reason": reason}),
            Body::Finished => json!({"event": "finished"}),
            Body::Failed(reason) => {
                json!({"event": "failed", "reason": secrets::removed(reason)})
            }
        }
    }
}
