use super::{comment, denials, docs, git, held, log, marker, outbound, run, stage};
use super::{Fault, Request, Verdict};
use crate::policy::{self, Call, Denial, Shell};
use serde_json::{json, Map, Value};
use std::panic::{catch_unwind, AssertUnwindSafe};

#[derive(Clone, Copy, PartialEq)]
pub enum Guard {
    Stage,
    Run,
    Zsh,
    Inline,
    Git,
    Outbound,
    Docs,
    Comment,
    Page,
}

pub const ALL: [Guard; 9] = [
    Guard::Stage,
    Guard::Run,
    Guard::Zsh,
    Guard::Inline,
    Guard::Git,
    Guard::Outbound,
    Guard::Docs,
    Guard::Comment,
    Guard::Page,
];

impl Guard {
    fn short(self) -> &'static str {
        match self {
            Guard::Stage => "stage",
            Guard::Run => "run",
            Guard::Zsh => "zsh",
            Guard::Inline => "inline",
            Guard::Git => "git",
            Guard::Outbound => "outbound",
            Guard::Docs => "docs",
            Guard::Comment => "comment",
            Guard::Page => "page",
        }
    }

    pub fn named(name: &str) -> Option<Guard> {
        ALL.into_iter().find(|guard| guard.short() == name)
    }

    pub fn name(self) -> String {
        format!("{}-guard", self.short())
    }

    fn reason(self, denial: &Denial) -> String {
        if matches!(self, Guard::Zsh | Guard::Inline) {
            return denial.reason.clone();
        }
        format!("{}: {}", self.name(), denial.reason)
    }
}

#[derive(Default)]
pub struct Answers {
    pub denials: Vec<String>,
    pub asks: Vec<String>,
    pub warnings: Vec<String>,
    pub found: Vec<Value>,
    pub fault: Option<String>,
}

impl Answers {
    fn warn(&mut self, warning: Option<&String>) {
        for line in warning.into_iter().flat_map(|text| text.split('\n')) {
            if !self.warnings.iter().any(|known| known == line) {
                self.warnings.push(line.to_string());
            }
        }
    }
}

fn shell_verdict(guard: Guard, call: &Call) -> Result<Verdict, Fault> {
    match call.shell {
        Shell::None => return Ok(Verdict::default()),
        Shell::Unread => return Err(Fault::new("WrongShape", "read-command")),
        Shell::Command => {}
    }
    let set = |name| std::env::var(name).unwrap_or_default();
    let denial = match guard {
        Guard::Zsh if set("SHELL").ends_with("zsh") => policy::zsh_denial(&call.command),
        Guard::Inline => policy::inline_denial(&call.command, &set("TMPDIR")),
        Guard::Git => return git::verdict(call),
        _ => None,
    };
    Ok(Verdict::of(denial))
}

fn verdict(request: &Request, guard: Guard) -> Result<Verdict, Fault> {
    let call = || (request.host.call)(&request.event, &request.folder);
    match guard {
        Guard::Run => run::verdict(request),
        Guard::Stage => stage::verdict(request),
        Guard::Docs => docs::verdict(&call()?),
        Guard::Comment => comment::verdict(request, &call()?),
        Guard::Outbound => outbound::verdict(request, &call()?),
        Guard::Page => {
            let call = call()?;
            Ok(Verdict::of(policy::page_denial(&call.command, &call.sent)))
        }
        Guard::Zsh | Guard::Inline | Guard::Git => shell_verdict(guard, &call()?),
    }
}

fn refusal(request: &Request, guard: Guard, denial: &Denial) -> Result<Option<String>, Fault> {
    let reason = guard.reason(denial);
    let Some(rule) = denial.rule else {
        return Ok(Some(reason));
    };
    if marker::lifted(&request.event, &guard.name(), rule)? {
        return Ok(None);
    }
    Ok(Some(reason + &marker::note(&guard.name(), rule)))
}

fn question(guard: Guard, verdict: &Verdict, lifted: &[String]) -> Option<String> {
    let lead = verdict.ask.as_ref()?;
    let mut text = format!("{}: {lead}", guard.name());
    if let Some(after) = &verdict.after_ask {
        for part in lifted.iter().chain(after) {
            text = text + " " + part;
        }
    }
    Some(text)
}

fn listed(guard: Guard, verdict: &Verdict, found: &mut Vec<Value>) {
    for denial in &verdict.denials {
        let note = denial.rule.map(|rule| marker::note(&guard.name(), rule));
        found.push(
            json!({"guard": guard.name(), "decision": "deny", "rule": denial.rule,
            "reason": guard.reason(denial), "note": note.unwrap_or_default()}),
        );
    }
    if let Some(reason) = question(guard, verdict, &[]) {
        found.push(json!({"guard": guard.name(), "decision": "ask", "reason": reason}));
    }
}

fn settle(request: &Request, guard: Guard, answers: &mut Answers) -> Result<(), Fault> {
    let verdict = verdict(request, guard)?;
    answers.warn(verdict.warning.as_ref());
    if request.asked.judge {
        listed(guard, &verdict, &mut answers.found);
        return Ok(());
    }
    let mut lifted = Vec::new();
    for denial in &verdict.denials {
        let refused = refusal(request, guard, denial)?;
        let lifts = refused.is_none();
        if !request.asked.by_codex() {
            denials::denied(request.session(), &guard.name(), denial.rule, lifts);
        }
        if let Some(reason) = refused {
            answers.denials.push(reason);
            break;
        }
        let rule = denial.rule.unwrap_or_default();
        lifted.push(policy::overridden(rule, &denial.reason));
    }
    answers.asks.extend(question(guard, &verdict, &lifted));
    Ok(())
}

fn each(
    guards: &[Guard],
    mut judge: impl FnMut(Guard) -> Result<(), Fault>,
    mut failed: impl FnMut(Guard, Fault),
) {
    for &guard in guards {
        let judged = catch_unwind(AssertUnwindSafe(|| judge(guard)));
        if let Err(fault) = judged.unwrap_or_else(|_| Err(Fault::new("Panic", "judge"))) {
            failed(guard, fault);
        }
    }
}

fn confirm_held(request: &Request, answers: &mut Answers) {
    if request.asked.judge || super::is_prompt(&request.event) {
        return;
    }
    let named = |id: &&str| id.chars().all(crate::runs::in_run_name);
    let Some(session) = request.session().filter(named) else {
        return;
    };
    let confirmed = catch_unwind(AssertUnwindSafe(|| held::confirm(request, session)));
    match confirmed.unwrap_or_else(|_| Err(Fault::new("Panic", "confirm"))) {
        Ok(unsure) => answers.warn(unsure.map(str::to_string).as_ref()),
        Err(fault) => {
            log::note("run-guard", &fault, "");
            answers.warn(Some(&held::UNSAVED.to_string()));
        }
    }
}

pub fn answers(request: &Request, guards: &[Guard]) -> Answers {
    let mut answers = Answers::default();
    confirm_held(request, &mut answers);
    let mut said = None;
    each(
        guards,
        |guard| settle(request, guard, &mut answers),
        |guard, fault| {
            let line = log::note(&guard.name(), &fault, "");
            said.get_or_insert(line);
            if !request.asked.by_codex() {
                denials::failed(request.session(), &guard.name());
            }
        },
    );
    answers.fault = said;
    answers
}

pub fn judged(found: &[Value], warnings: &[String], one: bool) -> String {
    let mut out = Map::new();
    if one {
        for entry in found {
            if entry["decision"] == "ask" {
                out.insert("ask".into(), entry["reason"].clone());
                continue;
            }
            for key in ["rule", "reason", "note"] {
                out.insert(key.into(), entry[key].clone());
            }
        }
    } else if !found.is_empty() {
        out.insert("found".into(), found.into());
    }
    if !warnings.is_empty() {
        out.insert("warning".into(), warnings.join("\n").into());
    }
    if out.is_empty() {
        return String::new();
    }
    Value::Object(out).to_string()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_guard_that_panics_is_a_fault_and_not_the_end_of_the_others() {
        let (mut judged, mut failed) = (Vec::new(), Vec::new());
        each(
            &[Guard::Zsh, Guard::Git],
            |guard| {
                judged.push(guard.short());
                assert!(guard != Guard::Zsh, "broken guard");
                Ok(())
            },
            |guard, fault| failed.push((guard.short(), fault.kind)),
        );
        assert_eq!(judged, ["zsh", "git"]);
        assert_eq!(failed, [("zsh", "Panic")]);
    }
}
