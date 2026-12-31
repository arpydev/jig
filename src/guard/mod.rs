mod chain;
mod comment;
mod denials;
mod docs;
mod git;
mod held;
mod log;
mod marker;
mod outbound;
mod python;
mod run;
mod stage;

pub use held::receipt;
pub use log::now;
pub use marker::typed;

use crate::cli::{Failure, Outcome};
use crate::json;
use crate::policy::{Call, Denial};
use crate::repo::{realpath, Settings};
use chain::Guard;
use serde_json::Value;
use std::io::Read as _;
use std::path::{Path, PathBuf};
use std::time::Instant;

pub const ARGS: &str =
    "<call|stage|run|zsh|inline|git|outbound|docs|comment|page> [--judge] [--typed|--not-typed] [--hook <path>]";
pub const ABOUT: &str = "Answers a guard's hook for the event on stdin. --judge prints the rule and reason, and spends no override. --typed says the developer typed the prompt, --not-typed that they didn't.";

type Answer = fn(event: &str, decision: Option<(&str, &str)>, warning: Option<&str>) -> String;

pub struct Host {
    pub call: fn(event: &Value, folder: &Path) -> Result<Call, Fault>,
    pub answer: Answer,
    pub own: fn(text: &str) -> String,
    pub prompts: fn(transcript: &Path, after: u64) -> Result<Vec<Prompt>, Fault>,
}

pub struct Prompt {
    pub at: u64,
    pub texts: Vec<String>,
    pub typed: bool,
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

struct Asked {
    guard: Option<Guard>,
    judge: bool,
    typed: bool,
    not_typed: bool,
    core: Option<PathBuf>,
    hook: Option<PathBuf>,
}

impl Asked {
    fn by_codex(&self) -> bool {
        self.judge || self.typed || self.not_typed
    }
}

#[derive(Default)]
struct Verdict {
    denials: Vec<Denial>,
    ask: Option<String>,
    after_ask: Option<Vec<String>>,
    warning: Option<String>,
}

impl Verdict {
    fn of(denial: Option<Denial>) -> Verdict {
        Verdict {
            denials: denial.into_iter().collect(),
            ..Verdict::default()
        }
    }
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
        "call" => None,
        one => Some(Guard::named(one)?),
    };
    let mut asked = Asked {
        guard,
        judge: false,
        typed: false,
        not_typed: false,
        core: None,
        hook: None,
    };
    while let Some((flag, after)) = rest.split_first() {
        rest = after;
        match flag.as_str() {
            "--judge" => asked.judge = true,
            "--typed" => asked.typed = true,
            "--not-typed" => asked.not_typed = true,
            "--hook" => {
                let (path, after) = rest.split_first()?;
                asked.core = core_beside(Path::new(path));
                asked.hook = Some(PathBuf::from(path));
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

struct Request<'a> {
    host: &'a Host,
    asked: Asked,
    event: Value,
    folder: PathBuf,
    until: Instant,
}

impl Request<'_> {
    fn session(&self) -> Option<&str> {
        self.event["session_id"]
            .as_str()
            .filter(|id| !id.is_empty())
    }

    fn answer(&self) -> Result<String, Fault> {
        let guards = self
            .asked
            .guard
            .map_or(chain::ALL.to_vec(), |one| vec![one]);
        let answers = chain::answers(self, &guards);
        if self.asked.judge {
            if let Some(line) = answers.fault {
                return Err(Fault::saying("Judged", "judge", line));
            }
            let one = self.asked.guard.is_some();
            return Ok(chain::judged(&answers.found, &answers.warnings, one));
        }
        let name = if self.asked.guard == Some(Guard::Run) && is_prompt(&self.event) {
            "UserPromptSubmit"
        } else {
            "PreToolUse"
        };
        let denied = answers.denials.join("\n");
        let asked = answers.asks.join("\n");
        let decision = if denied.is_empty() {
            (!asked.is_empty()).then_some(("ask", asked.as_str()))
        } else {
            Some(("deny", denied.as_str()))
        };
        let warning = answers.warnings.join("\n");
        let warning = (!warning.is_empty()).then_some(warning.as_str());
        Ok((self.host.answer)(name, decision, warning))
    }
}

fn answered(host: &Host, cwd: &Path, asked: Asked) -> Result<String, Fault> {
    let until = python::deadline();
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
        until,
    }
    .answer()
}

pub fn run(host: &Host, cwd: &Path, args: &[String]) -> Outcome {
    let asked = asked(args).ok_or(Failure::Usage)?;
    let (judge, by_codex) = (asked.judge, asked.by_codex());
    let guard = asked
        .guard
        .map_or_else(|| "call-guard".to_string(), Guard::name);
    answered(host, cwd, asked).or_else(|fault| {
        let line = match fault.kind {
            "Judged" => fault.said.unwrap_or_default(),
            _ => log::note(&guard, &fault, ""),
        };
        if judge {
            return Err(Failure::Stopped(1, line));
        }
        if !by_codex {
            denials::failed(None, &guard);
        }
        Ok(String::new())
    })
}
