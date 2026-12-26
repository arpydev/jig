use super::{log, python, Fault, Request, Verdict};
use crate::json;
use crate::policy::{self, Call, Denial, Shell};
use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};

const GUARD: &str = "outbound-guard";

#[derive(Default)]
struct Report {
    answered: bool,
    write: Option<String>,
    denials: Vec<Denial>,
    warnings: Vec<String>,
    failed: Vec<String>,
    finished: Vec<String>,
    done: bool,
}

impl Report {
    fn take(&mut self, line: &str) -> Option<bool> {
        let answer = json::read(line).ok()?;
        let answer = answer.as_object()?;
        if answer.contains_key("done") {
            self.done = true;
            return Some(true);
        }
        if let Some(write) = answer.get("write") {
            self.answered = true;
            self.write = write.as_str().map(str::to_string);
            return Some(false);
        }
        let name = answer.get("name")?.as_str()?.to_string();
        if answer.contains_key("failed") {
            self.failed.push(name.clone());
        }
        if let Some(reason) = answer.get("deny").and_then(Value::as_str) {
            self.denials.push(Denial {
                rule: (!answer.contains_key("final")).then(|| &*name.clone().leak()),
                reason: reason.to_string(),
            });
        }
        if let Some(lines) = answer.get("warn").and_then(Value::as_array) {
            let lines = lines.iter().filter_map(Value::as_str);
            self.warnings.extend(lines.map(str::to_string));
            self.finished.push(name);
        }
        Some(false)
    }

    fn unfinished(&mut self, checks: &[PathBuf], kind: &'static str) {
        let names = checks.iter().filter_map(|path| path.file_stem()?.to_str());
        let names = names.map(|name| name.replace('_', "-"));
        let left: Vec<String> = names.filter(|name| !self.finished.contains(name)).collect();
        let fault = Fault {
            said: Some(left.join(", ")),
            ..Fault::new(kind, "outbound-checks")
        };
        log::note(GUARD, &fault, "");
        self.failed.extend(left);
    }
}

fn folder(request: &Request) -> Option<PathBuf> {
    let set = std::env::var_os("OUTBOUND_CHECKS_DIR").filter(|dir| !dir.is_empty());
    set.map(PathBuf::from).or_else(|| {
        Some(
            request
                .asked
                .hook
                .as_ref()?
                .parent()?
                .join("outbound-checks"),
        )
    })
}

fn checks_in(folder: &Path) -> Vec<PathBuf> {
    let found = fs::read_dir(folder).into_iter().flatten().flatten();
    let mut checks: Vec<PathBuf> = found
        .map(|entry| entry.path())
        .filter(|path| {
            let name = path.file_name().and_then(|name| name.to_str());
            name.is_some_and(|name| !name.starts_with('.'))
                && path.extension().is_some_and(|ext| ext == "py")
        })
        .collect();
    checks.sort();
    checks
}

fn declares_writes(checks: &[PathBuf]) -> bool {
    checks.iter().any(|path| {
        fs::read(path).is_ok_and(|bytes| String::from_utf8_lossy(&bytes).contains("WRITES"))
    })
}

struct Outgoing<'a> {
    call: &'a Call,
    known: Option<(usize, &'static str)>,
}

impl Outgoing<'_> {
    fn input(&self, folder: &Path) -> String {
        let readings = |step: &policy::Step| {
            let texts = step.readings.iter().map(|(text, _)| text.clone());
            texts.collect::<Vec<_>>()
        };
        let connector = self.call.connector.as_ref();
        let known = self
            .known
            .map(|(segment, label)| json!({"segment": segment, "label": label}));
        json!({
            "dir": folder,
            "text": connector.is_none().then_some(&self.call.command),
            "data": connector.map(|connector| &connector.input),
            "cwd": self.call.folder,
            "segments": self.call.steps.iter().map(readings).collect::<Vec<_>>(),
            "known": known,
        })
        .to_string()
    }

    fn checked(&self, request: &Request) -> Report {
        let mut report = Report::default();
        let Some(folder) = folder(request) else {
            return report;
        };
        let checks = checks_in(&folder);
        let shell = self.call.connector.is_none();
        let asked = self.known.is_some() || shell && declares_writes(&checks);
        if checks.is_empty() || !asked {
            return report;
        }
        let core = request.asked.core.as_deref();
        let ran = core.ok_or("NoCore").and_then(|core| {
            let runner = core.join("hooks/outbound-runner.py");
            let input = self.input(&folder);
            python::run(&runner, &[], input, request.until, |line| report.take(line))
        });
        let ran = match ran {
            Ok(()) if !report.done => Err("Stopped"),
            ran => ran,
        };
        if let Err(kind) = ran {
            report.unfinished(&checks, kind);
        }
        report
    }
}

fn known(call: &Call) -> Option<(usize, &'static str)> {
    policy::built_in(&call.steps)
        .or_else(|| policy::publishes(&call.command).then_some((call.steps.len(), "publish.py")))
}

pub fn verdict(request: &Request, call: &Call) -> Result<Verdict, Fault> {
    let connector = call.connector.as_ref();
    let found = match (connector, &call.shell) {
        (Some(_), _) => Some((0, "")),
        (None, Shell::None) => return Ok(Verdict::default()),
        (None, Shell::Unread) => return Err(Fault::new("WrongShape", "read-command")),
        (None, Shell::Command) => known(call),
    };
    let outgoing = Outgoing { call, known: found };
    let report = outgoing.checked(request);
    let unclassified = !request.asked.judge && !report.failed.is_empty();
    let label = match connector {
        Some(connector) => Some(connector.action.clone()),
        None if report.answered => report.write.clone(),
        None => outgoing
            .known
            .map(|(_, label)| label)
            .or_else(|| unclassified.then_some("not classified"))
            .map(str::to_string),
    };
    let Some(label) = label else {
        if request.asked.judge && !report.failed.is_empty() {
            return Err(Fault::new("CheckFailed", "outbound-checks"));
        }
        return Ok(Verdict::default());
    };
    let mut after = report.warnings;
    after.extend(policy::failures(&report.failed));
    Ok(Verdict {
        denials: report.denials,
        ask: Some(policy::question(&label, connector.is_some())),
        after_ask: Some(after),
        warning: None,
    })
}
