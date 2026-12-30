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
pub use print::place_after;
use serde_json::{json, Map, Value};

const CAP: usize = 16_000;

#[derive(Debug, Clone)]
pub enum Body {
    Message(String),
    Action {
        call: String,
        kind: Action,
        detail: String,
        change: Option<Change>,
    },
    Result {
        call: String,
        failed: bool,
        text: String,
        line: Option<u64>,
    },
    Started(String),
    Gap(String),
    Missing(String),
    Finished,
    Failed(String),
}

#[derive(Debug, Clone)]
pub struct Change {
    pub old: String,
    pub new: String,
}

#[derive(Debug, Clone)]
pub struct Event {
    pub id: String,
    pub time: String,
    pub body: Body,
    pub facts: Map<String, Value>,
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
            facts: Map::new(),
        };
        Batch {
            session: session.to_string(),
            parent,
            events: vec![gap],
            position: 0,
        }
    }
}

fn capped(text: String, limit: usize) -> (String, usize) {
    let length = text.chars().count();
    if length <= limit {
        return (text, length);
    }
    let start = text.chars().take(limit / 2);
    let end = text.chars().skip(length - (limit - limit / 2));
    (start.chain(end).collect(), length)
}

fn marked(text: String, limit: usize) -> String {
    let (kept, length) = capped(text, limit);
    if length <= limit {
        return kept;
    }
    let start: String = kept.chars().take(limit / 2).collect();
    let end: String = kept.chars().skip(limit / 2).collect();
    format!("{start}\n[shortened]\n{end}")
}

fn changed(change: &Change) -> Value {
    let old = secrets::removed(&change.old);
    let new = secrets::removed(&change.new);
    let room = CAP.saturating_sub(new.chars().count()).max(CAP / 2);
    let limit = old.chars().count().min(room);
    json!({"old": marked(old, limit), "new": marked(new, CAP - limit)})
}

fn action(call: &str, kind: Action, detail: &str, change: Option<&Change>) -> Value {
    let detail = secrets::removed(detail);
    let detail = match kind {
        Action::Other | Action::Question => marked(detail, CAP),
        _ => detail,
    };
    let kind = match kind {
        Action::Command => "command",
        Action::Edit => "edit",
        Action::Other => "other",
        Action::Question => "question",
    };
    let mut row = json!({"event": "action", "call": call, "kind": kind, "detail": detail});
    if let Some(change) = change {
        row["change"] = changed(change);
    }
    row
}

fn result(call: &str, failed: bool, text: &str, line: Option<u64>) -> Value {
    let (kept, length) = capped(secrets::removed(text), CAP);
    let shortened = length > CAP;
    let mut row = json!({"event": "result", "call": call, "failed": failed, "text": kept,
        "shortened": shortened, "length": length});
    if let Some(line) = line {
        row["line"] = line.into();
    }
    row
}

impl Body {
    fn fields(&self) -> Value {
        match self {
            Body::Message(text) => json!({"event": "message", "text": secrets::removed(text)}),
            Body::Action {
                call,
                kind,
                detail,
                change,
            } => action(call, *kind, detail, change.as_ref()),
            Body::Result {
                call,
                failed,
                text,
                line,
            } => result(call, *failed, text, *line),
            Body::Started(by) => json!({"event": "started", "by": by}),
            Body::Gap(reason) | Body::Missing(reason) => json!({"event": "gap", "reason": reason}),
            Body::Finished => json!({"event": "finished"}),
            Body::Failed(reason) => {
                json!({"event": "failed", "reason": secrets::removed(reason)})
            }
        }
    }
}
