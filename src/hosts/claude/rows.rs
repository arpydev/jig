use crate::guard::{Fault, Prompt};
use crate::json;
use regex::{Captures, Regex};
use serde_json::Value;
use std::fs::File;
use std::io::{Read as _, Seek as _, SeekFrom};
use std::path::Path;
use std::sync::LazyLock;

const BY_HAND: [&str; 3] = ["typed", "sdk", "queued"];

static OPENER: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r#"<(system-reminder)>|<(pasted_content)\b( id="[^"]*")?[^>]*>"#,
        "|<(launch-selected-element|preview-annotation-context)>",
    ))
    .unwrap()
});

fn closer(opened: &Captures) -> String {
    let tag = (opened.get(1))
        .or_else(|| opened.get(2))
        .or_else(|| opened.get(4));
    let id = opened.get(3).map_or("", |found| found.as_str());
    format!("</{}{id}>", tag.map_or("", |found| found.as_str()))
}

pub fn own(text: &str) -> String {
    let mut kept = String::new();
    let mut from = 0;
    while let Some(opened) = OPENER.captures_at(text, from) {
        let (start, inside) = opened.get(0).map_or((0, 0), |all| (all.start(), all.end()));
        kept.push_str(&text[from..start]);
        let closer = closer(&opened);
        let rest = &text[inside..];
        let end = if opened.get(2).is_some() {
            rest.find(&closer)
        } else {
            rest.rfind(&closer)
        };
        from = end.map_or(text.len(), |found| inside + found + closer.len());
    }
    kept.push_str(&text[from..]);
    kept
}

fn words_of(content: &Value) -> String {
    if let Some(text) = content.as_str() {
        return own(text);
    }
    let blocks = content.as_array().into_iter().flatten();
    let texts = blocks.filter_map(|block| block["text"].as_str());
    texts.map(own).collect::<Vec<_>>().join("\n")
}

fn between<'a>(text: &'a str, tag: &str) -> Option<&'a str> {
    let after = text.split_once(&format!("<{tag}>"))?.1;
    Some(after.rsplit_once(&format!("</{tag}>"))?.0)
}

fn command(content: &Value) -> Option<Vec<String>> {
    let text = content.as_str()?;
    text.strip_prefix("<command-")?;
    let args = between(text, "command-args")?;
    let name = between(text, "command-name").unwrap_or_default();
    Some(vec![own(args), own(&format!("{name} {args}"))])
}

fn marked_human(row: &Value) -> bool {
    let not_typed = row.get("hostSaysNotTyped");
    row["origin"]["kind"] == "human"
        && row["isMeta"] != true
        && not_typed.is_none_or(|said| said == false)
}

fn by_a_program(row: &Value) -> bool {
    let entrypoint = row["entrypoint"].as_str().unwrap_or_default();
    let desktop_only = row["promptSource"] == "sdk" && entrypoint != "claude-desktop";
    row["entrypointInherited"] == true || entrypoint.starts_with("sdk-") || desktop_only
}

fn sent(row: &Value, at: u64) -> Prompt {
    let content = &row["message"]["content"];
    let source = row["promptSource"].as_str();
    let command = command(content).filter(|_| source.is_none());
    let by_hand = command.is_some() || source.is_some_and(|source| BY_HAND.contains(&source));
    Prompt {
        at,
        texts: command.unwrap_or_else(|| vec![words_of(content)]),
        typed: marked_human(row) && by_hand && !by_a_program(row),
    }
}

fn prompt_of(row: &Value, at: u64) -> Option<Prompt> {
    if row["isSidechain"] == true {
        return None;
    }
    let queued = &row["attachment"];
    if row["type"] == "user" {
        return Some(sent(row, at));
    }
    (queued["type"] == "queued_command").then(|| Prompt {
        at,
        texts: vec![words_of(&queued["prompt"])],
        typed: marked_human(queued) && !by_a_program(row),
    })
}

pub(super) fn added(path: &Path, after: u64) -> std::io::Result<Vec<u8>> {
    let mut file = File::open(path)?;
    if file.metadata()?.len() < after {
        return Err(std::io::ErrorKind::UnexpectedEof.into());
    }
    file.seek(SeekFrom::Start(after))?;
    let mut bytes = Vec::new();
    file.read_to_end(&mut bytes)?;
    Ok(bytes)
}

pub fn prompts(path: &Path, after: u64) -> Result<Vec<Prompt>, Fault> {
    let bytes = match added(path, after) {
        Ok(bytes) => bytes,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(Vec::new()),
        Err(_) => return Err(Fault::new("IoError", "read-transcript")),
    };
    let whole = bytes
        .split_inclusive(|&byte| byte == b'\n')
        .filter(|line| line.ends_with(b"\n"));
    let mut found = Vec::new();
    let mut at = after;
    for bytes in whole {
        let line = String::from_utf8_lossy(bytes);
        if !line.trim().is_empty() {
            let row = json::read(&line).map_err(|_| Fault::new("NotJson", "read-transcript"))?;
            found.extend(prompt_of(&row, at));
        }
        at += bytes.len() as u64;
    }
    Ok(found)
}
