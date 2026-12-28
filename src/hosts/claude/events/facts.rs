use crate::events::{Body, Change};
use serde_json::{Map, Value};

fn origin(value: &Value) -> &Value {
    let own = &value["origin"];
    if own.is_object() {
        own
    } else {
        &value["attachment"]["origin"]
    }
}

pub fn from_peer(value: &Value) -> bool {
    origin(value)["kind"] == "peer"
}

fn typed_by_developer(value: &Value) -> bool {
    origin(value)["kind"] == "human" && value["hostSaysNotTyped"] != true
}

fn author(value: &Value, side: bool) -> Option<&'static str> {
    if value["type"] == "assistant" {
        Some("agent")
    } else if side || from_peer(value) {
        Some("session")
    } else {
        typed_by_developer(value).then_some("developer")
    }
}

pub fn of_message(value: &Value, side: bool, body: &Body) -> Map<String, Value> {
    let mut facts = Map::new();
    let mut add = |key: &str, fact: Option<&str>| {
        if let Some(fact) = fact {
            facts.insert(key.to_string(), fact.into());
        }
    };
    if matches!(body, Body::Message(_)) {
        add("author", author(value, side));
    }
    let model = value["message"]["model"].as_str();
    add("model", model.filter(|model| *model != "<synthetic>"));
    add("folder", value["cwd"].as_str());
    facts
}

pub fn change(block: &Value) -> Option<Change> {
    let input = &block["input"];
    let (old, new) = match block["name"].as_str()? {
        "Edit" => (input["old_string"].as_str()?, input["new_string"].as_str()?),
        "Write" => ("", input["content"].as_str()?),
        _ => return None,
    };
    Some(Change {
        old: old.to_string(),
        new: new.to_string(),
    })
}

pub fn line(row: &Value) -> Option<u64> {
    let hunk = &row["toolUseResult"]["structuredPatch"][0];
    let lines = hunk["lines"].as_array().into_iter().flatten();
    let context = lines
        .take_while(|line| line.as_str().is_some_and(|line| line.starts_with(' ')))
        .count();
    Some(hunk["newStart"].as_u64()?.saturating_add(context as u64))
}

pub fn peer_text(value: &Value) -> Option<&str> {
    from_peer(value)
        .then(|| origin(value)["body"].as_str())
        .flatten()
}

pub fn starter<'a>(value: &'a Value, session: &str) -> Option<&'a str> {
    let sessions = value["sessions"].as_array()?.iter();
    let mut launched =
        sessions.filter(|entry| entry["via"] == "launch" && entry["started"] == session);
    launched.find_map(|entry| entry["id"].as_str())
}
