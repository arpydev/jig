mod log;
mod secrets;
#[cfg(test)]
mod tests;

use crate::launch::Action;
pub use log::{Figures, Log};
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
}

#[derive(Debug, Clone)]
pub struct Event {
    pub id: String,
    pub time: String,
    pub body: Body,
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

fn action(call: &str, kind: Action, detail: &str) -> Value {
    let kind = match kind {
        Action::Command => "command",
        Action::Edit => "edit",
        Action::Other => "other",
    };
    let detail = secrets::removed(detail);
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
            Body::Gap(reason) => json!({"event": "gap", "reason": reason}),
        }
    }
}
