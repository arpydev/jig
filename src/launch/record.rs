use super::process::Process;
use super::{Ask, Mode};
use serde_json::{json, Value};
use std::fs::{self, File};
use std::io::Read as _;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const VERSION: u64 = 1;
const MARKER: &str = "Jig launch ";

pub(super) fn launch_of(text: &str) -> Option<&str> {
    let id = text.strip_prefix(MARKER)?.lines().next()?;
    let known = !id.is_empty() && id.chars().all(|c| c.is_ascii_hexdigit() || c == '-');
    known.then_some(id)
}

pub fn wrote_brief(text: &str) -> bool {
    launch_of(text).is_some()
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Status {
    Launched,
    Joined,
    Ended,
    Failed,
}

const STATUSES: [(Status, &str); 4] = [
    (Status::Launched, "launched"),
    (Status::Joined, "joined"),
    (Status::Ended, "ended"),
    (Status::Failed, "failed"),
];

#[derive(Debug, Clone, PartialEq)]
pub struct Launch {
    pub id: String,
    pub host: String,
    pub ask: Ask,
    pub started: SystemTime,
    pub status: Status,
    pub session: Option<String>,
    pub process: Option<Process>,
    pub result: Option<String>,
    pub said: Option<String>,
    pub turn: Option<u64>,
    pub turn_ended: Option<PathBuf>,
}

pub(super) fn new_id() -> Result<String, String> {
    let mut bytes = [0u8; 16];
    File::open("/dev/urandom")
        .and_then(|mut f| f.read_exact(&mut bytes))
        .map_err(|e| format!("can't make a launch ID: {e}"))?;
    bytes[6] = bytes[6] & 0x0f | 0x40;
    bytes[8] = bytes[8] & 0x3f | 0x80;
    let n = u128::from_be_bytes(bytes);
    Ok(format!(
        "{:08x}-{:04x}-{:04x}-{:04x}-{:012x}",
        n >> 96,
        n >> 80 & 0xffff,
        n >> 64 & 0xffff,
        n >> 48 & 0xffff,
        n & 0xffff_ffff_ffff
    ))
}

fn name<T: PartialEq + Copy>(table: &[(T, &'static str)], value: T) -> &'static str {
    table
        .iter()
        .find(|(v, _)| *v == value)
        .map_or("", |(_, n)| n)
}

fn named<T: Copy>(table: &[(T, &'static str)], value: &Value) -> Option<T> {
    table
        .iter()
        .find(|(_, n)| value == n)
        .map(|(value, _)| *value)
}

fn text(value: &Value) -> Option<String> {
    value.as_str().map(ToString::to_string)
}

impl Launch {
    pub fn new(host: &str, ask: &Ask) -> Result<Launch, String> {
        Ok(Launch {
            id: new_id()?,
            host: host.to_string(),
            ask: ask.clone(),
            started: SystemTime::now(),
            status: Status::Launched,
            session: None,
            process: None,
            result: None,
            said: None,
            turn: Some(0),
            turn_ended: None,
        })
    }

    pub fn marker(&self) -> String {
        format!("{MARKER}{}", self.id)
    }

    pub fn prompt(&self) -> String {
        let run = self
            .ask
            .run
            .iter()
            .fold(String::new(), |_, run| format!("Run: {run}\n"));
        format!(
            "{}\nRole: {}\n{run}Worktree: {}\n\n{}",
            self.marker(),
            self.ask.role,
            self.ask.worktree.display(),
            self.ask.text
        )
    }

    fn json(&self) -> Value {
        let started = self.started.duration_since(UNIX_EPOCH).unwrap_or_default();
        json!({
            "version": VERSION,
            "id": self.id,
            "host": self.host,
            "mode": name(&super::MODES, self.ask.mode),
            "role": self.ask.role,
            "run": self.ask.run,
            "worktree": self.ask.worktree.to_string_lossy(),
            "text": self.ask.text,
            "started": started.as_secs(),
            "status": name(&STATUSES, self.status),
            "session": self.session,
            "pid": self.process.as_ref().map(|process| process.pid),
            "pidStarted": self.process.as_ref().and_then(|process| process.started.clone()),
            "pidBoot": self.process.as_ref().and_then(|process| process.boot.clone()),
            "pidNamespace": self.process.as_ref().and_then(|process| process.namespace.clone()),
            "result": self.result,
            "model": self.ask.model,
            "phase": self.ask.phase,
            "said": self.said,
            "turn": self.turn,
        })
    }

    fn parse(value: &Value) -> Option<Launch> {
        Some(Launch {
            id: text(&value["id"])?,
            host: text(&value["host"])?,
            ask: Ask {
                mode: named::<Mode>(&super::MODES, &value["mode"])?,
                role: text(&value["role"])?,
                run: text(&value["run"]),
                worktree: PathBuf::from(value["worktree"].as_str()?),
                text: text(&value["text"])?,
                model: text(&value["model"]),
                phase: text(&value["phase"]),
                auto: false,
            },
            started: UNIX_EPOCH + Duration::from_secs(value["started"].as_u64()?),
            status: named(&STATUSES, &value["status"])?,
            session: text(&value["session"]),
            process: value["pid"]
                .as_u64()
                .and_then(|pid| u32::try_from(pid).ok())
                .map(|pid| Process {
                    pid,
                    started: text(&value["pidStarted"]),
                    boot: text(&value["pidBoot"]),
                    namespace: text(&value["pidNamespace"]),
                }),
            result: text(&value["result"]),
            said: text(&value["said"]),
            turn: value["turn"].as_u64(),
            turn_ended: None,
        })
    }
}

pub struct Records {
    pub(super) folder: PathBuf,
    pub runs: PathBuf,
}

impl Records {
    pub fn new(run_data: &Path) -> Records {
        Records {
            folder: run_data.join("launches"),
            runs: run_data.join("runs"),
        }
    }

    pub fn path(&self, id: &str) -> PathBuf {
        self.folder.join(format!("{id}.json"))
    }

    pub fn lock(&self) -> Result<File, String> {
        let path = self.folder.join(".lock");
        fs::create_dir_all(&self.folder)
            .and_then(|()| File::create(&path))
            .and_then(|file| file.lock().map(|()| file))
            .map_err(|e| format!("can't lock {}: {e}", path.display()))
    }

    pub fn save(&self, launch: &Launch) -> Result<(), String> {
        let path = self.path(&launch.id);
        let fresh = self.folder.join(format!("{}.new", launch.id));
        fs::create_dir_all(&self.folder)
            .and_then(|()| fs::write(&fresh, format!("{:#}\n", launch.json())))
            .and_then(|()| fs::rename(&fresh, &path))
            .map_err(|e| format!("can't save {}: {e}", path.display()))
    }

    fn read(path: &Path) -> Result<Launch, String> {
        let shown = path.display();
        let text = fs::read_to_string(path).map_err(|e| format!("can't read {shown}: {e}"))?;
        let value: Value =
            serde_json::from_str(&text).map_err(|e| format!("{shown} is not valid JSON: {e}"))?;
        if value["version"].as_u64().is_some_and(|v| v > VERSION) {
            return Err(format!("{shown} was written by a newer jig; update jig"));
        }
        Launch::parse(&value).ok_or_else(|| format!("{shown} is not a launch this jig can read"))
    }

    pub fn load(&self, id: &str) -> Result<Launch, String> {
        let known = !id.is_empty() && id.chars().all(|c| c.is_ascii_hexdigit() || c == '-');
        if !known || !self.path(id).is_file() {
            return Err(format!("no launch '{id}' in {}", self.folder.display()));
        }
        Records::read(&self.path(id))
    }

    fn all(&self) -> Result<Vec<Result<Launch, String>>, String> {
        let entries = match fs::read_dir(&self.folder) {
            Ok(entries) => entries,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(Vec::new()),
            Err(e) => return Err(format!("can't read {}: {e}", self.folder.display())),
        };
        let paths = entries.flatten().map(|entry| entry.path());
        Ok(paths
            .filter(|path| path.extension().is_some_and(|e| e == "json"))
            .map(|path| Records::read(&path))
            .collect())
    }

    pub fn readable(&self) -> Result<impl Iterator<Item = Launch>, String> {
        Ok(self.all()?.into_iter().flatten())
    }

    pub fn report_unreadable(&self) -> Result<(), String> {
        for problem in self.all()?.into_iter().filter_map(Result::err) {
            eprintln!("Skipped a launch record: {problem}. If it was for this brief, its session may still be running.");
        }
        Ok(())
    }

    pub fn unfinished(&self, ask: &Ask, host: Option<&str>) -> Result<Option<Launch>, String> {
        Ok(self.readable()?.find(|launch| {
            launch.status == Status::Launched
                && launch.ask.same_assignment(ask)
                && host.is_none_or(|host| host == launch.host)
        }))
    }
}
