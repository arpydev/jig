mod facts;
#[cfg(test)]
mod facts_tests;
#[cfg(test)]
mod fixture_tests;
#[cfg(test)]
mod tests;

use super::{action, rows};
use crate::events::{Batch, Body, Event};
use crate::guard;
use crate::launch;
use regex::Regex;
use serde_json::Value;
use std::fs;
use std::io::ErrorKind;
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

static APP_BLOCKS: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        "(?s)<system-reminder>.*?</system-reminder>",
        "|<launch-selected-element>.*?</launch-selected-element>",
        "|<preview-annotation-context>.*?</preview-annotation-context>",
    ))
    .expect("the pattern is fixed")
});

struct Row<'a> {
    value: &'a Value,
    id: &'a str,
    time: &'a str,
    side: bool,
}

impl Row<'_> {
    fn event(&self, id: String, body: Body) -> Event {
        let time = self.time.to_string();
        let facts = facts::of_message(self.value, self.side, &body);
        Event {
            id,
            time,
            body,
            facts,
        }
    }

    fn part(&self, at: usize, body: Body) -> Event {
        self.event(format!("{}:{at}", self.id), body)
    }
}

fn bare(id: String, time: String, body: Body) -> Event {
    let facts = serde_json::Map::new();
    Event {
        id,
        time,
        body,
        facts,
    }
}

fn gap(id: String, time: &str, reason: &str) -> Event {
    let time = time.to_string();
    bare(id, time, Body::Gap(reason.to_string()))
}

fn said(row: &Row, at: usize, text: &str) -> Option<Event> {
    let typed = row.value["type"] != "assistant";
    let text = if typed {
        APP_BLOCKS.replace_all(text, "")
    } else {
        text.into()
    };
    let text = text.trim();
    if text.is_empty() {
        return None;
    }
    let body = if row.value["isApiErrorMessage"] == true {
        Body::Failed(text.to_string())
    } else {
        Body::Message(text.to_string())
    };
    Some(row.part(at, body))
}

fn called(row: &Row, block: &Value) -> Option<Event> {
    let call = block["id"].as_str()?.to_string();
    let launch::Event::Action(kind, detail) = action(block) else {
        return None;
    };
    let detail = match kind {
        launch::Action::Other => format!("{detail} {}", block["input"]),
        _ => detail,
    };
    let id = call.clone();
    let change = facts::change(block);
    let body = Body::Action {
        call,
        kind,
        detail,
        change,
    };
    Some(row.event(id, body))
}

fn result_text(content: &Value) -> String {
    if let Some(text) = content.as_str() {
        return text.to_string();
    }
    let items = content.as_array().into_iter().flatten();
    let texts = items.map(|item| match item["text"].as_str() {
        Some(text) => text.to_string(),
        None => format!("[{}]", item["type"].as_str().unwrap_or("unknown")),
    });
    texts.collect::<Vec<_>>().join("\n")
}

fn answered(row: &Row, block: &Value) -> Option<Event> {
    let call = block["tool_use_id"].as_str()?.to_string();
    let id = format!("{call}:result");
    let failed = block["is_error"] == true;
    let text = result_text(&block["content"]);
    let line = facts::line(row.value);
    let body = Body::Result {
        call,
        failed,
        text,
        line,
    };
    Some(row.event(id, body))
}

fn of_block(row: &Row, at: usize, block: &Value) -> Option<Event> {
    let unread = || Some(row.part(at, Body::Gap("a block can't be read".to_string())));
    match block["type"].as_str() {
        Some("text") => said(row, at, block["text"].as_str().unwrap_or_default()),
        Some("tool_use") => called(row, block).or_else(unread),
        Some("tool_result") => answered(row, block).or_else(unread),
        Some("image") => said(row, at, "[image not saved]"),
        Some("thinking" | "redacted_thinking" | "document") => None,
        _ => unread(),
    }
}

fn ended(row: &Row) -> Option<Event> {
    if row.value["toolEndsTurn"] == true {
        return Some(row.event(format!("{}:finished", row.id), Body::Finished));
    }
    let message = &row.value["message"];
    let blocks = message["content"].as_array()?;
    let spoke = blocks.iter().any(|block| block["type"] == "text");
    if !spoke || message["stop_reason"] != "end_turn" {
        return None;
    }
    let id = format!("{}:finished", message["id"].as_str().unwrap_or(row.id));
    Some(row.event(id, Body::Finished))
}

fn queued(row: &Row) -> Vec<Event> {
    let prompt = &row.value["attachment"]["prompt"];
    let blocks = prompt.as_array().into_iter().flatten();
    let texts: Vec<&str> = match prompt.as_str() {
        Some(text) => vec![text],
        None => blocks.filter_map(|block| block["text"].as_str()).collect(),
    };
    said(row, 0, &texts.join("\n")).into_iter().collect()
}

fn of_row(row: &Row) -> Option<Vec<Event>> {
    if let Some(text) = facts::peer_text(row.value) {
        return Some(said(row, 0, text).into_iter().collect());
    }
    if row.value["type"] == "attachment" {
        return Some(queued(row));
    }
    let content = &row.value["message"]["content"];
    if let Some(text) = content.as_str() {
        return Some(said(row, 0, text).into_iter().collect());
    }
    let blocks = content.as_array()?.iter().enumerate();
    let events = blocks.filter_map(|(at, block)| of_block(row, at, block));
    Some(events.chain(ended(row)).collect())
}

fn sent_while_working(value: &Value) -> bool {
    let queued = &value["attachment"];
    queued["type"] == "queued_command"
        && queued["commandMode"] == "prompt"
        && (queued["isMeta"] != true || facts::from_peer(value))
}

fn kept(value: &Value, side: bool) -> bool {
    let speaks =
        matches!(value["type"].as_str(), Some("user" | "assistant")) || sent_while_working(value);
    let peer = value["type"] == "user" && value["origin"]["kind"] == "peer";
    let apps_own = value["isMeta"] == true && !peer
        || value["isCompactSummary"] == true
        || value["origin"]["kind"] == "task-notification";
    speaks && !apps_own && (side || value["isSidechain"] != true)
}

struct Reading<'a> {
    session: &'a str,
    side: bool,
    time: String,
    events: Vec<Event>,
}

impl Reading<'_> {
    fn unread(&mut self, at: u64) {
        if self.time.is_empty() {
            self.time = guard::now();
        }
        let id = format!("gap:{}:{at}", self.session);
        self.events.push(gap(id, &self.time, "a row can't be read"));
    }

    fn started(&mut self, value: &Value) {
        let Some(by) = facts::starter(value, self.session) else {
            return;
        };
        let id = format!("started:{}:{by}", self.session);
        let time = match self.time.as_str() {
            "" => guard::now(),
            time => time.to_string(),
        };
        self.events
            .push(bare(id, time, Body::Started(by.to_string())));
    }

    fn line(&mut self, line: &[u8], at: u64) {
        let Ok(value) = serde_json::from_slice::<Value>(line) else {
            return self.unread(at);
        };
        if !value.is_object() {
            return self.unread(at);
        }
        if let Some(time) = value["timestamp"].as_str() {
            self.time = time.to_string();
        }
        if value["type"] == "derived-from" && !self.side {
            return self.started(&value);
        }
        if !kept(&value, self.side) {
            return;
        }
        let row = value["uuid"].as_str().map(|id| Row {
            value: &value,
            id,
            time: &self.time,
            side: self.side,
        });
        match row.and_then(|row| of_row(&row)) {
            Some(events) => self.events.extend(events),
            None => self.unread(at),
        }
    }
}

fn missing(session: &str, parent: Option<String>) -> Batch {
    Batch::unreadable(session, parent, "no transcript")
}

fn batch(path: &Path, session: &str, parent: Option<String>, from: u64) -> Batch {
    let (bytes, from) = match rows::added(path, from) {
        Ok(bytes) => (bytes, from),
        Err(e) if e.kind() == ErrorKind::UnexpectedEof => {
            (rows::added(path, 0).unwrap_or_default(), 0)
        }
        Err(_) => return missing(session, parent),
    };
    let mut reading = Reading {
        session,
        side: parent.is_some(),
        time: String::new(),
        events: Vec::new(),
    };
    let mut position = from;
    let lines = bytes.split_inclusive(|&byte| byte == b'\n');
    for line in lines.filter(|line| line.ends_with(b"\n")) {
        if !line.trim_ascii().is_empty() {
            reading.line(line, position);
        }
        position += line.len() as u64;
    }
    Batch {
        session: session.to_string(),
        parent,
        events: reading.events,
        position,
    }
}

struct Agent {
    name: String,
    path: PathBuf,
    meta: Value,
}

fn agents(folder: &Path) -> Vec<Agent> {
    let entries = fs::read_dir(folder).into_iter().flatten().flatten();
    let paths = entries.map(|entry| entry.path());
    let transcripts = paths.filter(|path| path.extension().is_some_and(|e| e == "jsonl"));
    let mut found: Vec<Agent> = transcripts
        .filter_map(|path| {
            let name = path.file_stem()?.to_str()?.to_string();
            let meta = fs::read_to_string(path.with_extension("meta.json"));
            let meta = serde_json::from_str(&meta.unwrap_or_default()).unwrap_or_default();
            Some(Agent { name, path, meta })
        })
        .collect();
    found.sort_by(|a, b| a.name.cmp(&b.name));
    found
}

fn calls(transcript: &str, tool: &str) -> bool {
    let rows = transcript
        .lines()
        .filter_map(|line| serde_json::from_str::<Value>(line).ok());
    let mut blocks = rows.filter_map(|row| row["message"]["content"].as_array().cloned());
    blocks.any(|blocks| {
        let mut blocks = blocks.iter();
        blocks.any(|block| block["type"] == "tool_use" && block["id"] == tool)
    })
}

fn starter<'a>(agent: &Agent, all: &'a [Agent], session: &'a str) -> &'a str {
    let nested = agent.meta["spawnDepth"].as_u64().is_some_and(|d| d > 1);
    let Some(tool) = agent.meta["toolUseId"].as_str().filter(|_| nested) else {
        return session;
    };
    let made_it =
        |other: &&Agent| fs::read_to_string(&other.path).is_ok_and(|text| calls(&text, tool));
    all.iter()
        .find(made_it)
        .map_or(session, |other| &other.name)
}

fn transcript(projects: &Path, session: &str) -> Option<PathBuf> {
    let file = format!("{session}.jsonl");
    let folders = fs::read_dir(projects).into_iter().flatten().flatten();
    let found = folders.map(|folder| folder.path().join(&file));
    let found = found.filter(|path| path.is_file());
    found.max_by_key(|path| path.metadata().map_or(0, |file| file.len()))
}

pub fn read(projects: &Path, session: &str, position: &dyn Fn(&str) -> u64) -> Vec<Batch> {
    let Some(path) = transcript(projects, session) else {
        return vec![missing(session, None)];
    };
    let all = agents(&path.with_extension("").join("subagents"));
    let subagents = all.iter().map(|agent| {
        let parent = starter(agent, &all, session).to_string();
        batch(
            &agent.path,
            &agent.name,
            Some(parent),
            position(&agent.name),
        )
    });
    let main = batch(&path, session, None, position(session));
    std::iter::once(main).chain(subagents).collect()
}
