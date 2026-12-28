use super::{Body, Event};
use crate::runs::{lock, replace};
use serde_json::{json, Value};
use std::collections::HashSet;
use std::fs::{self, DirBuilder, OpenOptions};
use std::io::{self, Write as _};
use std::os::unix::fs::{DirBuilderExt as _, OpenOptionsExt as _, PermissionsExt as _};
use std::path::{Path, PathBuf};

const VERSION: u32 = 1;

#[derive(Debug, PartialEq)]
pub struct Figures {
    pub session: String,
    pub events: usize,
    pub gaps: usize,
    pub shortened: usize,
    pub kept: u64,
    pub length: u64,
}

pub struct Log {
    folder: PathBuf,
    run: String,
}

fn failed(path: &Path) -> impl Fn(io::Error) -> String + '_ {
    move |e| format!("can't save events in {}: {e}", path.display())
}

fn rows(path: &Path) -> Result<Vec<Value>, String> {
    let bytes = fs::read(path).map_err(|e| format!("can't read {}: {e}", path.display()))?;
    let text = String::from_utf8_lossy(&bytes);
    let rows = text
        .lines()
        .filter_map(|line| serde_json::from_str(line).ok());
    Ok(rows.collect())
}

fn private(path: &Path) -> io::Result<fs::File> {
    let file = OpenOptions::new()
        .create(true)
        .append(true)
        .mode(0o600)
        .open(path)?;
    file.set_permissions(fs::Permissions::from_mode(0o600))?;
    Ok(file)
}

fn add(path: &Path, lines: &str) -> io::Result<()> {
    let whole = fs::read(path).map_or(true, |old| old.last().is_none_or(|&b| b == b'\n'));
    let start = if whole { "" } else { "\n" };
    private(path)?.write_all(format!("{start}{lines}").as_bytes())
}

fn figures_of(session: String, rows: &[Value]) -> Figures {
    let sum = |key: &str| rows.iter().filter_map(|row| row[key].as_u64()).sum();
    let kept = rows.iter().filter(|row| row["event"] == "result");
    let kept = kept.filter_map(|row| row["text"].as_str());
    Figures {
        session,
        events: rows.len(),
        gaps: rows.iter().filter(|row| row["event"] == "gap").count(),
        shortened: rows.iter().filter(|row| row["shortened"] == true).count(),
        kept: kept.map(|text| text.chars().count() as u64).sum(),
        length: sum("length"),
    }
}

impl Log {
    pub fn open(runs: &Path, run: &str) -> Log {
        Log {
            folder: runs.join(format!("{run}-events")),
            run: run.to_string(),
        }
    }

    pub(super) fn file(&self, session: &str) -> PathBuf {
        self.folder.join(format!("{session}.jsonl"))
    }

    pub(super) fn sessions(&self) -> Result<Vec<String>, String> {
        let entries = match fs::read_dir(&self.folder) {
            Ok(entries) => entries,
            Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(Vec::new()),
            Err(e) => return Err(format!("can't read {}: {e}", self.folder.display())),
        };
        let paths = entries.flatten().map(|entry| entry.path());
        let saved = paths.filter(|path| path.extension().is_some_and(|e| e == "jsonl"));
        let mut names: Vec<String> = saved
            .filter_map(|path| Some(path.file_stem()?.to_str()?.to_string()))
            .collect();
        names.sort();
        Ok(names)
    }

    pub fn of_session(&self, session: &str) -> Result<Option<Vec<Value>>, String> {
        if !self.sessions()?.iter().any(|saved| saved == session) {
            return Ok(None);
        }
        rows(&self.file(session)).map(Some)
    }

    pub fn events(&self) -> Result<Vec<Value>, String> {
        let mut all = Vec::new();
        for session in self.sessions()? {
            all.extend(rows(&self.file(&session))?);
        }
        Ok(all)
    }

    pub fn figures(&self) -> Result<Vec<Figures>, String> {
        let sessions = self.sessions()?.into_iter();
        sessions
            .map(|session| {
                let rows = rows(&self.file(&session))?;
                Ok(figures_of(session, &rows))
            })
            .collect()
    }

    pub fn position(&self, session: &str) -> u64 {
        let path = self.folder.join(format!("{session}.position"));
        let text = fs::read_to_string(path).unwrap_or_default();
        text.trim().parse().unwrap_or(0)
    }

    fn row(&self, session: &str, parent: Option<&str>, event: &Event) -> Value {
        let mut row = json!({"version": VERSION, "id": event.id, "time": event.time,
            "run": self.run, "session": session, "parentSession": parent});
        if let (Some(row), Value::Object(fields)) = (row.as_object_mut(), event.body.fields()) {
            row.extend(fields);
            row.extend(event.facts.clone());
        }
        row
    }

    fn lines(
        &self,
        session: &str,
        parent: Option<&str>,
        events: &[Event],
    ) -> Result<String, String> {
        if events.is_empty() {
            return Ok(String::new());
        }
        let copied = !rows(&self.file(session)).unwrap_or_default().is_empty();
        let saved = self.events()?;
        let mut known: HashSet<&str> = saved.iter().filter_map(|row| row["id"].as_str()).collect();
        let fresh = events
            .iter()
            .filter(|event| !(copied && matches!(event.body, Body::Missing(_))))
            .filter(|event| known.insert(&event.id));
        Ok(fresh
            .map(|event| self.row(session, parent, event).to_string() + "\n")
            .collect())
    }

    pub fn append(
        &self,
        session: &str,
        parent: Option<&str>,
        events: &[Event],
        position: u64,
    ) -> Result<(), String> {
        let mark = self.folder.join(format!("{session}.position"));
        let same = |text: String| text == position.to_string();
        if events.is_empty() && fs::read_to_string(&mark).is_ok_and(same) {
            return Ok(());
        }
        let mut folder = DirBuilder::new();
        folder.recursive(true).mode(0o700);
        folder.create(&self.folder).map_err(failed(&self.folder))?;
        let _held = lock(&self.folder, ".lock")?;
        let file = self.file(session);
        let lines = self.lines(session, parent, events)?;
        add(&file, &lines).map_err(failed(&file))?;
        replace(&mark, position.to_string())
            .and_then(|()| fs::set_permissions(&mark, fs::Permissions::from_mode(0o600)))
            .map_err(failed(&mark))
    }
}
