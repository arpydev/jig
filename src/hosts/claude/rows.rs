use crate::guard::{Fault, Prompt};
use crate::json;
use regex::Regex;
use serde_json::Value;
use std::fs::File;
use std::io::{Read as _, Seek as _, SeekFrom};
use std::path::Path;
use std::sync::LazyLock;

const BY_HAND: [&str; 3] = ["typed", "sdk", "queued"];

static ASIDE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?s)<system-reminder>.*?(?:</system-reminder>|\z)|<pasted_content\b[^>]*>.*?(?:</pasted_content\b[^>]*>|\z)")
        .unwrap()
});

pub fn own(text: &str) -> String {
    ASIDE.replace_all(text, "").into_owned()
}

fn words_of(content: &Value) -> String {
    if let Some(text) = content.as_str() {
        return own(text);
    }
    let blocks = content.as_array().into_iter().flatten();
    let texts = blocks.filter_map(|block| block["text"].as_str());
    texts.map(own).collect::<Vec<_>>().join("\n")
}

fn marked_human(row: &Value) -> bool {
    let not_typed = row.get("hostSaysNotTyped");
    row["origin"]["kind"] == "human"
        && row["isMeta"] != true
        && not_typed.is_none_or(|said| said == false)
}

fn prompt_of(row: &Value) -> Option<Prompt> {
    if row["isSidechain"] == true {
        return None;
    }
    let queued = &row["attachment"];
    if row["type"] == "user" {
        let source = row["promptSource"].as_str().unwrap_or_default();
        return Some(Prompt {
            text: words_of(&row["message"]["content"]),
            typed: marked_human(row) && BY_HAND.contains(&source),
        });
    }
    (queued["type"] == "queued_command").then(|| Prompt {
        text: words_of(&queued["prompt"]),
        typed: marked_human(queued),
    })
}

fn added(path: &Path, after: u64) -> std::io::Result<Vec<u8>> {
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
    let text = String::from_utf8_lossy(&bytes);
    let whole = text
        .split_inclusive('\n')
        .filter(|line| line.ends_with('\n'));
    let mut found = Vec::new();
    for line in whole.filter(|line| !line.trim().is_empty()) {
        let row = json::read(line).map_err(|_| Fault::new("NotJson", "read-transcript"))?;
        found.extend(prompt_of(&row));
    }
    Ok(found)
}
