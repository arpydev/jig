use super::sections::Document;
use crate::repo::skill_file;
use serde_json::Value;
use std::fs;
use std::io::ErrorKind;
use std::path::{Path, PathBuf};

pub fn read(path: &Path) -> Result<Option<String>, String> {
    match fs::read_to_string(path) {
        Ok(text) => Ok(Some(text)),
        Err(e) if e.kind() == ErrorKind::NotFound => Ok(None),
        Err(e) => Err(format!("can't read {}: {e}", path.display())),
    }
}

pub struct Piece {
    pub path: PathBuf,
    pub heading: Option<String>,
    pub section: Option<String>,
    pub text: String,
}

fn saved(key: &str, path: &Path, text: &str) -> Option<Piece> {
    let text = text.trim_matches('\n').trim_end();
    (!text.is_empty()).then(|| Piece {
        path: path.to_path_buf(),
        heading: None,
        section: Some(key.to_string()),
        text: text.to_string(),
    })
}

pub fn saved_text(state: &Value, key: &str, path: &Path) -> Option<Piece> {
    saved(key, path, state[key].as_str()?)
}

pub fn saved_list(state: &Value, key: &str, path: &Path) -> Option<Piece> {
    let items = state[key].as_array()?.iter().filter_map(Value::as_str);
    let lines: Vec<String> = items.map(|item| format!("- {item}")).collect();
    saved(key, path, &lines.join("\n"))
}

pub struct Record {
    path: PathBuf,
    document: Document,
}

impl Record {
    pub fn read(path: PathBuf) -> Result<Record, String> {
        let document = Document::parse(&read(&path)?.unwrap_or_default());
        Ok(Record { path, document })
    }

    pub fn body(&mut self, name: &str) -> Option<Piece> {
        let section = self.document.take(name)?;
        Some(Piece {
            path: self.path.clone(),
            heading: None,
            section: Some(section.name),
            text: section.body,
        })
    }

    pub fn headed(&mut self, name: &'static str) -> Result<Piece, &'static str> {
        let piece = self.body(name).ok_or(name)?;
        Ok(Piece {
            heading: piece.section.clone(),
            ..piece
        })
    }

    pub fn rest(self) -> Option<Piece> {
        let text = self.document.rest();
        (!text.is_empty()).then_some(Piece {
            path: self.path,
            heading: None,
            section: None,
            text,
        })
    }
}

fn row(text: &str, phase: &str) -> Option<String> {
    let start = format!("| {phase} |");
    let line = text.lines().find(|line| line.starts_with(&start))?;
    Some(line.to_string())
}

pub fn reference(phase: &str) -> Result<Piece, String> {
    let has_file = matches!(phase, "plan" | "build" | "verify" | "review");
    let path = if has_file {
        skill_file("implement", &format!("references/{phase}.md"))
    } else {
        skill_file("implement", "SKILL.md")
    };
    let text = read(&path)?.ok_or_else(|| format!("{} is missing", path.display()))?;
    if has_file {
        return Ok(Piece {
            path,
            heading: None,
            section: None,
            text: text.trim_end().to_string(),
        });
    }
    let text = row(&text, phase)
        .ok_or_else(|| format!("{} has no row for the {phase} phase", path.display()))?;
    Ok(Piece {
        path,
        heading: None,
        section: Some(phase.to_string()),
        text,
    })
}
