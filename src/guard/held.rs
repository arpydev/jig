use super::{log, marker, Fault, Request};
use crate::launch::wrote_brief;
use crate::policy::{self, Lifting};
use serde_json::{json, Map, Value};
use std::fs;
use std::path::Path;

const FIELD: &str = "unconfirmed";
const UNSURE: &str =
    "Jig: the words that lift a guard weren't taken, as jig couldn't confirm you typed them.";

#[derive(Clone, Copy)]
enum Author {
    Developer,
    Other,
    NotYet,
}

fn words_of(held: &Value) -> Lifting {
    let text = |value: &Value| value.as_str().unwrap_or_default().to_string();
    let overrides = held["overrides"].as_array().into_iter().flatten();
    Lifting {
        adhoc: held["adhoc"] == true,
        overrides: overrides
            .map(|entry| (text(&entry["guard"]), text(&entry["reason"])))
            .collect(),
    }
}

fn entries(said: &Lifting) -> Vec<Value> {
    let entry = |(guard, reason): &(String, String)| json!({"guard": guard, "reason": reason});
    said.overrides.iter().map(entry).collect()
}

fn release(marker: &mut Map<String, Value>, said: &Lifting) {
    if said.adhoc {
        marker.insert("adhoc".into(), true.into());
    }
    let waiting = marker.entry("overrides").or_insert_with(|| json!([]));
    if let Some(waiting) = waiting.as_array_mut() {
        waiting.extend(entries(said));
    }
}

fn author(request: &Request, held: &Value) -> Author {
    let path = Path::new(held["transcript"].as_str().unwrap_or_default());
    let after = held["after"].as_u64().unwrap_or_default();
    let rows = match (request.host.prompts)(path, after) {
        Ok(rows) => rows,
        Err(fault) => {
            log::note("run-guard", &fault, "");
            return Author::Other;
        }
    };
    let said = words_of(held);
    let mut found = Author::NotYet;
    for row in rows.iter().filter(|row| policy::lifting(&row.text) == said) {
        if row.typed {
            return Author::Developer;
        }
        found = Author::Other;
    }
    found
}

fn settle(marker: &mut Map<String, Value>, held: &Value, by: Author) -> bool {
    if marker.get(FIELD) != Some(held) {
        return false;
    }
    let warned = held["warned"] == true;
    match by {
        Author::Developer => release(marker, &words_of(held)),
        Author::Other => {}
        Author::NotYet => {
            marker[FIELD]["warned"] = true.into();
            return !warned;
        }
    }
    marker.remove(FIELD);
    matches!(by, Author::Other) && !warned
}

pub fn confirm(request: &Request, session: &str) -> Result<Option<&'static str>, Fault> {
    let saved = marker::saved(session);
    let Some(held) = saved.get(FIELD).filter(|held| held.is_object()) else {
        return Ok(None);
    };
    let by = author(request, held);
    let mut warn = false;
    marker::update(session, |marker| warn = settle(marker, held, by))?;
    Ok(warn.then_some(UNSURE))
}

fn waiting(request: &Request, said: &Lifting) -> Value {
    let transcript = request.event["transcript_path"]
        .as_str()
        .unwrap_or_default();
    let after = fs::metadata(transcript).map_or(0, |found| found.len());
    json!({"transcript": transcript, "after": after, "adhoc": said.adhoc, "overrides": entries(said)})
}

pub fn hold(request: &Request, session: &str) -> Result<(), Fault> {
    let prompt = request.event["prompt"].as_str().unwrap_or_default();
    let said = if wrote_brief(prompt) {
        Lifting::default()
    } else {
        policy::lifting(&(request.host.own)(prompt))
    };
    let lifts = said != Lifting::default();
    if !lifts && !marker::saved(session).contains_key(FIELD) {
        return Ok(());
    }
    marker::update(session, |marker| {
        marker.remove(FIELD);
        match lifts {
            true if request.asked.typed => release(marker, &said),
            true => {
                marker.insert(FIELD.into(), waiting(request, &said));
            }
            false => {}
        }
    })
}
