mod asked;
mod checkpoint;
mod free;
mod handoff;
mod leaving;
mod said;

use crate::cli::{say, Failure, Outcome};
use crate::policy::stage_over;
use crate::repo::{helper, Settings};
use crate::runs::{self, calling_session, place_of, stage_of, Locked};
use crate::transition::triage;
use asked::{Asked, Move};
pub use checkpoint::WAITS;
pub use free::{free, ABOUT as FREE_ABOUT, ARGS as FREE_ARGS};
use handoff::Handoff;
use leaving::{note_version, uncommitted, Bend};
use said::{read_now, Brief};
use serde_json::{json, Map, Value};
use std::fs;
use std::path::Path;
use std::process::{Command, Stdio};

pub const ARGS: &str = "<ticket> <phase> [--approved] [--to <host>] [--no-pr <reason>] [--skip-diagram <reason>] [--not-signed-off <reason>] [--oversized] | <ticket> <phase> --reopen [--oversized] | <ticket> --check [--oversized]";
pub const ABOUT: &str = "Moves a ticket run to a phase, or back with --reopen, ending the session's stage when a new one starts. Waits for the developer's yes (--approved) at each checkpoint their autonomy level doesn't pass. --check only checks the handoff.";

pub struct HostRules {
    pub usual: &'static str,
    pub stops_at_review: &'static str,
    pub why_it_stops: &'static str,
    pub model: fn(stage: &str) -> &'static str,
    pub stage_ended: fn(runs: &Path, ticket: &str),
}

impl HostRules {
    fn has(&self, name: &str) -> bool {
        [self.usual, self.stops_at_review].contains(&name)
    }
}

struct Step<'a> {
    rules: &'a HostRules,
    settings: &'a Settings,
    runs: &'a Path,
    cwd: &'a Path,
    session: &'a str,
    asked: &'a Move,
}

struct Next {
    ends: bool,
    handoff_time: Option<f64>,
    host: String,
    why: String,
    bends: Vec<Bend>,
}

pub fn run(rules: &HostRules, cwd: &Path, args: &[String]) -> Outcome {
    let asked = Asked::read(args, rules)?;
    let settings = Settings::load(cwd)?;
    let runs = settings.runs()?;
    let asked = match asked {
        Asked::Move(asked) => asked,
        Asked::Check { ticket, oversized } => {
            return Ok(check(rules, cwd, &runs, &ticket, oversized)?);
        }
    };
    let session = calling_session()?;
    let session = session.ok_or("no session id: set JIG_SESSION_ID".to_string())?;
    let step = Step {
        rules,
        settings: &settings,
        runs: &runs,
        cwd,
        session: &session,
        asked: &asked,
    };
    step.make(say)?;
    Ok(String::new())
}

pub fn for_session(
    rules: &HostRules,
    settings: &Settings,
    cwd: &Path,
    session: &str,
    args: &[String],
) -> Result<(), Failure> {
    let Asked::Move(asked) = Asked::read(args, rules)? else {
        return Err(Failure::Usage);
    };
    let step = Step {
        rules,
        settings,
        runs: &settings.runs()?,
        cwd,
        session,
        asked: &asked,
    };
    step.make(|_| Ok(()))
}

fn started(runs: &Path, ticket: &str) -> Result<(), String> {
    if runs.join(format!("{ticket}-implement.json")).exists() {
        return Ok(());
    }
    Err(format!(
        "no run for {ticket}; run `stage.py start {ticket}` first"
    ))
}

fn open(runs: &Path, ticket: &str) -> Result<Locked, String> {
    started(runs, ticket)?;
    Locked::ticket(runs, ticket)
}

fn check(
    rules: &HostRules,
    cwd: &Path,
    runs: &Path,
    ticket: &str,
    oversized: bool,
) -> Result<String, String> {
    started(runs, ticket)?;
    let state = runs::ticket(runs, ticket)?;
    let phase = state["phase"].as_str().unwrap_or_default();
    let handoff = Handoff {
        cwd,
        runs,
        ticket,
        phase,
        oversized,
    };
    let problems = handoff.problems(&state, None);
    if !problems.is_empty() {
        return Err(format!("handoff not ready:\n- {}", problems.join("\n- ")));
    }
    let path = handoff.path();
    let brief = Brief {
        rules,
        state: &state,
        ticket,
        phase,
        handoff: &path,
        oversized,
    };
    let bytes = fs::metadata(&path).map_or(0, |file| file.len());
    Ok(format!(
        "Handoff OK ({bytes} bytes). Brief for the fresh session:\n{}\n",
        brief.text()
    ))
}

fn list<'a>(state: &'a mut Value, key: &str) -> &'a mut Vec<Value> {
    if !state[key].is_array() {
        state[key] = json!([]);
    }
    state[key].as_array_mut().expect("it was just made a list")
}

fn add_once(names: &mut Vec<Value>, name: &str) {
    if !names.iter().any(|known| known == name) {
        names.push(json!(name));
    }
}

fn drop_key(state: &mut Value, key: &str) {
    if let Some(fields) = state.as_object_mut() {
        fields.shift_remove(key);
    }
}

fn python(cwd: &Path, args: &[&str]) {
    let ran = Command::new("python3")
        .arg(helper("implement", "scripts/for_jig.py"))
        .args(args)
        .arg("--repo")
        .arg(cwd)
        .stdin(Stdio::null())
        .status();
    if let Err(e) = ran {
        eprintln!("warning: can't run python3 for `{}`: {e}", args[0]);
    }
}

impl Step<'_> {
    fn make(&self, tell: fn(&str) -> Result<(), String>) -> Result<(), Failure> {
        let mut held = open(self.runs, &self.asked.ticket)?;
        let said = match self.left_behind(&held.state) {
            Some(said) => said,
            None => self.take(&mut held)?,
        };
        let state_file = held.state_file();
        drop(held);
        tell(&said)?;
        python(
            self.cwd,
            &["stats", &state_file.to_string_lossy(), self.session],
        );
        (self.rules.stage_ended)(self.runs, &self.asked.ticket);
        Ok(self.forget()?)
    }

    fn handoff(&self) -> Handoff<'_> {
        Handoff {
            cwd: self.cwd,
            runs: self.runs,
            ticket: &self.asked.ticket,
            phase: self.asked.phase,
            oversized: self.asked.oversized,
        }
    }

    fn record(&self, said: &str) -> Value {
        let asked = self.asked;
        json!({"session": self.session, "phase": asked.phase, "reopen": asked.reopen, "to": asked.to, "said": said})
    }

    fn left_behind(&self, state: &Value) -> Option<String> {
        let said = state["advancing"]["said"].as_str()?;
        let same = state["advancing"] == self.record(said) && state["phase"] == self.asked.phase;
        same.then(|| said.to_string())
    }

    fn forget(&self) -> Result<(), String> {
        let mut held = open(self.runs, &self.asked.ticket)?;
        if self.left_behind(&held.state).is_none() {
            return Ok(());
        }
        drop_key(&mut held.state, "advancing");
        held.save()
    }

    fn take(&self, held: &mut Locked) -> Result<String, Failure> {
        let next = if self.asked.reopen {
            self.reopening(&held.state)?
        } else {
            self.leaving(&mut held.state)?
        };
        let passed = self.checkpoint(held)?;
        for bend in &next.bends {
            let mut args = vec!["bend", bend.rule, &bend.reason, &bend.what, self.session];
            args.extend(passed.retried.then_some("--once"));
            python(self.cwd, &args);
        }
        if self.asked.reopen {
            triage::retire(self.runs, &self.asked.ticket)?;
        }
        let said = passed.note + &self.settle(&mut held.state, &next);
        held.state["advancing"] = self.record(&said);
        held.save()?;
        Ok(said)
    }

    fn leaving(&self, state: &mut Value) -> Result<Next, String> {
        if stage_over(state, self.session) {
            return Err(format!(
                "this session's stage is over; write the handoff, run `~/.jig/bin/jig advance {} --check`, and offer a fresh session",
                self.asked.ticket
            ));
        }
        self.in_its_worktree(state)?;
        let bends = self.bends(state)?;
        let old = stage_of(state["phase"].as_str().unwrap_or_default());
        let phase = self.asked.phase;
        let stays = state["stay"].as_array();
        let stays = stays.is_some_and(|stay| stay.iter().any(|s| s == self.session));
        let ends = stage_of(phase) > old && !stays;
        let (host, why) = self.next_host(state, ends)?;
        let handoff_time = if ends {
            uncommitted(state)?;
            let why =
                format!("stage {old} ends here and the {phase} phase runs in a fresh session");
            self.handoff().require(state, &why)?
        } else {
            None
        };
        Ok(Next {
            ends,
            handoff_time,
            host,
            why,
            bends,
        })
    }

    fn next_host(&self, state: &Value, ends: bool) -> Result<(String, String), String> {
        let HostRules {
            usual,
            stops_at_review: stops,
            why_it_stops: because,
            ..
        } = *self.rules;
        let late = place_of(self.asked.phase) >= place_of("review");
        let current = state["owner"]["host"].as_str().unwrap_or(usual);
        let to = self.asked.to.as_deref();
        let (next, why) = match to {
            None if late && current == stops => (usual, format!(" ({because})")),
            _ => (to.unwrap_or(current), String::new()),
        };
        if late && next == stops {
            return Err(because.to_string());
        }
        if !ends && to.is_some() {
            return Err(
                "--to names the host for the next stage, and this advance stays in the same session"
                    .to_string(),
            );
        }
        if !ends && late && state["hosts"][self.session] == stops {
            return Err(because.to_string());
        }
        Ok((next.to_string(), why))
    }

    fn reopening(&self, state: &Value) -> Result<Next, String> {
        if stage_over(state, self.session) {
            return Err("this session's stage is over; carry on in a fresh session".to_string());
        }
        let phase = self.asked.phase;
        let current = state["phase"].as_str().unwrap_or_default();
        if place_of(phase) >= place_of(current) {
            return Err(format!(
                "reopen goes back: {phase} is not before the current {current} phase; use advance"
            ));
        }
        uncommitted(state)?;
        let why = format!("reopening at {phase} runs it in a fresh session; the handoff holds the agreed scope change and any acceptance criterion it changes, with the new wording drafted");
        Ok(Next {
            ends: true,
            handoff_time: self.handoff().require(state, &why)?,
            host: String::new(),
            why: String::new(),
            bends: Vec::new(),
        })
    }

    fn settle(&self, state: &mut Value, next: &Next) -> String {
        let (ticket, phase) = (&self.asked.ticket, self.asked.phase);
        let letter = stage_of(phase);
        let old = stage_of(state["phase"].as_str().unwrap_or_default());
        if state["phase"] != phase {
            drop_key(state, "checkpoint");
        }
        state["phase"] = json!(phase);
        state["stage"] = json!(letter);
        if !next.ends {
            self.note_phase(state);
            note_version(state, phase);
            let read = read_now(phase);
            return format!(
                "{ticket}: {phase} phase (stage {letter}), same session. Read now: {read}\n"
            );
        }
        add_once(list(state, "ended_sessions"), self.session);
        state["handoff_time"] = json!(next.handoff_time);
        let moved = if self.asked.reopen {
            list(state, "stay").retain(|session| session != self.session);
            format!("{ticket}: reopened at the {phase} phase (stage {letter}); it runs in a fresh session, then every later phase runs again, review and retro included.")
        } else {
            self.name_host(state, next);
            let (host, why) = (&next.host, &next.why);
            format!("{ticket}: stage {old} is over; the {phase} phase runs in a fresh session on {host}{why}.")
        };
        let brief = Brief {
            rules: self.rules,
            state,
            ticket,
            phase,
            handoff: &self.handoff().path(),
            oversized: self.asked.oversized,
        };
        format!("{moved}\n{}", brief.to_offer())
    }

    fn note_phase(&self, state: &mut Value) {
        if !state["phases_of"].is_object() {
            state["phases_of"] = json!(Map::new());
        }
        add_once(
            list(&mut state["phases_of"], self.session),
            self.asked.phase,
        );
    }

    fn name_host(&self, state: &mut Value, next: &Next) {
        let current = state["owner"]["host"].as_str().unwrap_or(self.rules.usual);
        let current = current.to_string();
        state["next_host"] = json!(next.host);
        if next.host != current {
            let reason = if next.why.is_empty() {
                format!("advance --to {}", next.host)
            } else {
                self.rules.why_it_stops.to_string()
            };
            let phase = self.asked.phase;
            list(state, "handovers")
                .push(json!({"from": current, "to": next.host, "phase": phase, "reason": reason}));
        }
    }
}
