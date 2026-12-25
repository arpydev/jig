mod log;
mod marker;
mod run;
mod stage;

use crate::cli::{Failure, Outcome};
use crate::json;
use crate::policy::{Call, Denial};
use crate::repo::{realpath, Settings};
use serde_json::{json, Value};
use std::io::Read as _;
use std::path::{Path, PathBuf};

pub const ARGS: &str = "<run|stage> [--judge] [--hook <path>]";
pub const ABOUT: &str = "Answers a guard's hook for the event on stdin. --judge prints the rule and reason, and spends no override.";

pub struct Host {
    pub call: fn(event: &Value, folder: &Path) -> Result<Call, Fault>,
    pub answer: fn(event: &str, deny: Option<&str>, warning: Option<&str>) -> String,
}

pub struct Fault {
    pub kind: &'static str,
    pub step: &'static str,
    pub said: Option<String>,
}

impl Fault {
    pub fn new(kind: &'static str, step: &'static str) -> Fault {
        Fault {
            kind,
            step,
            said: None,
        }
    }

    fn saying(kind: &'static str, step: &'static str, said: impl Into<String>) -> Fault {
        Fault {
            said: Some(said.into()),
            ..Fault::new(kind, step)
        }
    }
}

#[derive(Clone, Copy, PartialEq)]
enum Guard {
    Run,
    Stage,
}

impl Guard {
    fn name(self) -> &'static str {
        match self {
            Guard::Run => "run-guard",
            Guard::Stage => "stage-guard",
        }
    }
}

struct Asked {
    guard: Guard,
    judge: bool,
    core: Option<PathBuf>,
}

#[derive(Default)]
struct Verdict {
    denial: Option<Denial>,
    warning: Option<String>,
}

struct Project {
    settings: Option<Settings>,
    warning: Option<String>,
}

fn project(path: &Path) -> Result<Project, Fault> {
    let found = Settings::for_guard(path)
        .map_err(|said| Fault::saying("Unreadable", "read-settings", said))?;
    let (settings, warning) = found.map_or((None, None), |(settings, warning)| {
        (Some(settings), warning)
    });
    Ok(Project { settings, warning })
}

fn core_beside(hook: &Path) -> Option<PathBuf> {
    Some(realpath(hook).parent()?.parent()?.to_path_buf())
}

fn asked(args: &[String]) -> Option<Asked> {
    let (name, mut rest) = args.split_first()?;
    let guard = match name.as_str() {
        "run" => Guard::Run,
        "stage" => Guard::Stage,
        _ => return None,
    };
    let mut asked = Asked {
        guard,
        judge: false,
        core: None,
    };
    while let Some((flag, after)) = rest.split_first() {
        rest = after;
        match flag.as_str() {
            "--judge" => asked.judge = true,
            "--hook" => {
                let (path, after) = rest.split_first()?;
                asked.core = core_beside(Path::new(path));
                rest = after;
            }
            _ => return None,
        }
    }
    Some(asked)
}

fn parse(text: &str) -> Result<Value, Fault> {
    let malformed = |said| Fault::saying("Malformed", "read-event", said);
    let event = json::read(text).map_err(|_| malformed("the event isn't JSON"))?;
    if event.is_object() {
        return Ok(event);
    }
    Err(malformed("the event isn't a JSON object"))
}

fn is_prompt(event: &Value) -> bool {
    event["hook_event_name"] == "UserPromptSubmit"
        || event.get("prompt").is_some() && event.get("tool_name").is_none()
}

fn judged(verdict: &Verdict, guard: Guard) -> String {
    let mut out = serde_json::Map::new();
    if let Some(denial) = &verdict.denial {
        let note = denial.rule.map(|rule| marker::note(guard.name(), rule));
        out.insert("rule".into(), json!(denial.rule));
        out.insert(
            "reason".into(),
            json!(format!("{}: {}", guard.name(), denial.reason)),
        );
        out.insert("note".into(), json!(note.unwrap_or_default()));
    }
    if let Some(warning) = &verdict.warning {
        out.insert("warning".into(), json!(warning));
    }
    if out.is_empty() {
        String::new()
    } else {
        Value::Object(out).to_string()
    }
}

struct Request<'a> {
    host: &'a Host,
    asked: Asked,
    event: Value,
    folder: PathBuf,
}

impl Request<'_> {
    fn session(&self) -> Option<&str> {
        self.event["session_id"]
            .as_str()
            .filter(|id| !id.is_empty())
    }

    fn verdict(&self) -> Result<Verdict, Fault> {
        match self.asked.guard {
            Guard::Run => run::verdict(self),
            Guard::Stage => stage::verdict(self),
        }
    }

    fn refusal(&self, denial: &Denial) -> Result<Option<String>, Fault> {
        let guard = self.asked.guard.name();
        let reason = format!("{guard}: {}", denial.reason);
        let Some(rule) = denial.rule else {
            return Ok(Some(reason));
        };
        if marker::lifted(&self.event, guard, rule)? {
            return Ok(None);
        }
        Ok(Some(reason + &marker::note(guard, rule)))
    }

    fn answer(&self) -> Result<String, Fault> {
        let verdict = self.verdict()?;
        if self.asked.judge {
            return Ok(judged(&verdict, self.asked.guard));
        }
        let reason = match &verdict.denial {
            Some(denial) => self.refusal(denial)?,
            None => None,
        };
        let name = if self.asked.guard == Guard::Run && is_prompt(&self.event) {
            "UserPromptSubmit"
        } else {
            "PreToolUse"
        };
        Ok((self.host.answer)(
            name,
            reason.as_deref(),
            verdict.warning.as_deref(),
        ))
    }
}

fn answered(host: &Host, cwd: &Path, asked: Asked) -> Result<String, Fault> {
    let mut bytes = Vec::new();
    std::io::stdin()
        .read_to_end(&mut bytes)
        .map_err(|_| Fault::new("IoError", "read-event"))?;
    let event = parse(&String::from_utf8_lossy(&bytes))?;
    let folder = event["cwd"].as_str().filter(|cwd| !cwd.is_empty());
    let folder = folder.map_or_else(|| cwd.to_path_buf(), PathBuf::from);
    Request {
        host,
        asked,
        event,
        folder,
    }
    .answer()
}

pub fn run(host: &Host, cwd: &Path, args: &[String]) -> Outcome {
    let asked = asked(args).ok_or(Failure::Usage)?;
    let (guard, judge) = (asked.guard.name(), asked.judge);
    answered(host, cwd, asked).or_else(|fault| {
        let line = log::note(guard, &fault, "");
        if judge {
            return Err(Failure::Stopped(1, line));
        }
        Ok(String::new())
    })
}
