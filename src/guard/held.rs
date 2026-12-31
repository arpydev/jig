use super::{log, marker, Fault, Request};
use crate::launch::{given, wrote_brief, Message};
use crate::policy::{self, Lifting};
use crate::repo::Settings;
use serde_json::{json, Map, Value};
use std::fs;
use std::path::Path;

const FIELD: &str = "unconfirmed";
const RECEIPTS: &str = "receipts";
const MOST: usize = 5;
const UNSURE: &str =
    "Jig: the words that lift a guard weren't taken, as jig couldn't confirm you typed them.";
const WAITING: &str =
    "Jig: the words that lift a guard are waiting until jig can confirm from the transcript that you typed them.";
const IN_A_BLOCK: &str =
    "Jig: the words that lift a guard weren't taken, as they sit in a pasted or app-added block.";
pub const UNSAVED: &str =
    "Jig: the words that lift a guard weren't taken, as jig couldn't save them.";
const NOT_YOURS: &str =
    "Jig: the words that lift a guard weren't taken, as you didn't start this thread.";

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

enum Author {
    Developer(u64),
    Other(Option<u64>),
    NotYet,
}

fn spent(held: &Value, at: u64) -> bool {
    let used = held["spent"].as_array().into_iter().flatten();
    used.into_iter().any(|row| row.as_u64() == Some(at))
}

fn author(request: &Request, held: &Value) -> Author {
    let path = Path::new(held["transcript"].as_str().unwrap_or_default());
    let after = held["after"].as_u64().unwrap_or_default();
    let rows = match (request.host.prompts)(path, after) {
        Ok(rows) => rows,
        Err(fault) => {
            log::note("run-guard", &fault, "");
            return Author::Other(None);
        }
    };
    let said = words_of(held);
    let mut same = rows
        .iter()
        .filter(|row| !spent(held, row.at))
        .filter(|row| row.texts.iter().any(|text| policy::lifting(text) == said))
        .peekable();
    let first = same.peek().map(|row| row.at);
    match same.find(|row| row.typed) {
        Some(row) => Author::Developer(row.at),
        None => first.map_or(Author::NotYet, |at| Author::Other(Some(at))),
    }
}

#[derive(Default)]
struct Judged {
    waiting: Vec<Value>,
    released: Vec<Lifting>,
    refused: bool,
    late: bool,
}

fn spend(waiting: &mut [Value], transcript: &Value, at: u64) {
    for held in waiting
        .iter_mut()
        .filter(|held| held["transcript"] == *transcript)
    {
        if let Some(used) = held["spent"].as_array_mut() {
            used.push(at.into());
        }
    }
}

fn judge(request: &Request, mut waiting: Vec<Value>) -> Judged {
    let mut judged = Judged::default();
    while !waiting.is_empty() {
        let mut held = waiting.remove(0);
        let unwarned = held["warned"] != true;
        let at = match author(request, &held) {
            Author::Developer(at) => {
                judged.released.push(words_of(&held));
                Some(at)
            }
            Author::Other(at) => {
                judged.refused = true;
                at
            }
            Author::NotYet => {
                judged.late |= unwarned;
                held["warned"] = true.into();
                judged.waiting.push(held.clone());
                None
            }
        };
        if let Some(at) = at {
            spend(&mut waiting, &held["transcript"], at);
            spend(&mut judged.waiting, &held["transcript"], at);
        }
    }
    judged
}

fn waiting_in(marker: &Map<String, Value>) -> Vec<Value> {
    let held = marker.get(FIELD).and_then(Value::as_array);
    let held = held.into_iter().flatten();
    held.filter(|held| held.is_object()).cloned().collect()
}

fn keep(marker: &mut Map<String, Value>, waiting: Vec<Value>) {
    if waiting.is_empty() {
        marker.remove(FIELD);
    } else {
        marker.insert(FIELD.into(), waiting.into());
    }
}

pub fn confirm(request: &Request, session: &str) -> Result<Option<&'static str>, Fault> {
    let found = waiting_in(&marker::saved(session));
    if found.is_empty() {
        return Ok(None);
    }
    let judged = judge(request, found.clone());
    let mut warning = None;
    marker::update(session, |marker| {
        if waiting_in(marker) != found {
            return;
        }
        for said in &judged.released {
            release(marker, said);
        }
        keep(marker, judged.waiting);
        warning = judged
            .refused
            .then_some(UNSURE)
            .or(judged.late.then_some(WAITING));
    })?;
    Ok(warning)
}

fn waiting(request: &Request, said: &Lifting) -> Value {
    let transcript = request.event["transcript_path"]
        .as_str()
        .unwrap_or_default();
    let after = fs::metadata(transcript).map_or(0, |found| found.len());
    json!({"transcript": transcript, "after": after, "spent": [], "adhoc": said.adhoc, "overrides": entries(said)})
}

fn add(request: &Request, marker: &mut Map<String, Value>, said: &Lifting) {
    let mut held = waiting_in(marker);
    held.push(waiting(request, said));
    held.drain(..held.len().saturating_sub(MOST));
    keep(marker, held);
}

pub fn receipt(session: &str, message: &Message) -> Result<(), String> {
    if policy::lifting(&message.words) == Lifting::default() {
        return Ok(());
    }
    let receipt = json!({"id": message.id, "words": message.words});
    marker::update(session, |marker| {
        let receipts = marker.entry(RECEIPTS).or_insert_with(|| json!([]));
        if let Some(receipts) = receipts.as_array_mut() {
            receipts.push(receipt);
        }
    })
    .map_err(|_| format!("can't write the marker of session {session}"))
}

fn is_the_prompt_of(message: &Message, prompt: &str) -> bool {
    let launch = format!("Jig launch {}\n", message.launch);
    let words = format!("\n\n{}", message.answer());
    prompt.starts_with(&launch) && prompt.ends_with(words.trim_end())
}

fn redeemed(
    request: &Request,
    marker: &Map<String, Value>,
    prompt: &str,
) -> Option<(Value, Message)> {
    let receipts = marker.get(RECEIPTS)?.as_array()?;
    if receipts.is_empty() {
        return None;
    }
    let run_data = Settings::load(&request.folder).ok()?.run_data().ok()?;
    receipts.iter().find_map(|receipt| {
        let message = given(&run_data, receipt["id"].as_str()?)?;
        let same = receipt["words"] == message.words && is_the_prompt_of(&message, prompt);
        same.then(|| (receipt.clone(), message))
    })
}

fn redeem(request: &Request, session: &str, prompt: &str) -> Result<(), Fault> {
    let prompt = prompt.trim();
    let Some((receipt, message)) = redeemed(request, &marker::saved(session), prompt) else {
        return Ok(());
    };
    marker::update(session, |marker| {
        let Some(receipts) = marker.get_mut(RECEIPTS).and_then(Value::as_array_mut) else {
            return;
        };
        let Some(at) = receipts.iter().position(|kept| *kept == receipt) else {
            return;
        };
        receipts.remove(at);
        release(marker, &policy::lifting(&message.words));
    })
}

pub fn hold(request: &Request, session: &str) -> Result<Option<&'static str>, Fault> {
    let prompt = request.event["prompt"].as_str().unwrap_or_default();
    let own = (request.host.own)(prompt);
    if wrote_brief(own.trim_start()) {
        redeem(request, session, &own)?;
        return Ok(None);
    }
    let said = policy::lifting(&own);
    if said == Lifting::default() {
        let dropped = policy::lifting(prompt) != said;
        return Ok(dropped.then_some(IN_A_BLOCK));
    }
    if request.asked.not_typed {
        return Ok(Some(NOT_YOURS));
    }
    marker::update(session, |marker| {
        if request.asked.typed {
            release(marker, &said);
        } else {
            add(request, marker, &said);
        }
    })?;
    Ok(None)
}
