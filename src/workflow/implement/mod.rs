mod outward;
mod relay;
mod texts;

use super::retro::check_transcripts;
use super::run::{finished, names, Run};
use super::Workflow;
use crate::cli::{Failure, Outcome};
use crate::launch::{parse, Ask, Hosts, InRun, Launcher, Session};
use crate::repo::Settings;
use crate::runs::{self, calling_session, place_of, stage_of, Kind, PHASES};
use crate::transition::{self, Hosts as Rules};
use serde_json::Value;
use std::path::{Path, PathBuf};
use texts::How;

pub const ARGS: &str = "[--host <host>] <ticket> [--approved <phase> | --say \"<answer>\"]";
pub const ABOUT: &str = "Carries one ticket from grill to retro, each stage in a fresh session: opened one after another in a terminal, or run in the background from a running session. Stops for your yes at each checkpoint; --approved passes on your yes to a phase, --say any other answer.";

const FROM_THE_BACKGROUND: &str = "this session runs a stage in the background, so it can't pass on the developer's yes or start another stage: end the turn with your report, and they answer in the conversation they started the ticket in";

pub enum Answer<'a> {
    Yes(&'a str),
    Say(&'a str),
}

pub struct Ticket<'a> {
    run: Run<'a>,
    rules: &'static Rules,
}

fn phase_of(state: &Value) -> &str {
    state["phase"].as_str().unwrap_or("grill")
}

fn over(state: &Value) -> Vec<&str> {
    let stay = names(state, "stay");
    let mut over = names(state, "ended_sessions");
    over.retain(|session| !stay.contains(session));
    over
}

fn named_by(ticket: &str) -> &str {
    let last = ticket.trim_end_matches('/').rsplit('/').next();
    last.unwrap_or_default().trim_start_matches('#')
}

pub fn run(roster: &'static Hosts, rules: &'static Rules, cwd: &Path, args: &[String]) -> Outcome {
    let (options, words) = parse(args, &["host", "approved", "say"]).ok_or(Failure::Usage)?;
    let [ticket] = words[..] else {
        return Err(Failure::Usage);
    };
    let answer = match (options.get("approved"), options.get("say")) {
        (None, None) => None,
        (Some(phase), None) if PHASES.contains(phase) => Some(Answer::Yes(phase)),
        (None, Some(text)) if !text.trim().is_empty() => Some(Answer::Say(text)),
        _ => return Err(Failure::Usage),
    };
    let workflow = Workflow::load(roster, cwd, options.get("host").copied())?;
    let run = Run {
        workflow,
        name: named_by(ticket),
    };
    Ticket { run, rules }.carry_on(answer)
}

pub fn resume(run: Run, rules: &'static Rules) -> Outcome {
    Ticket { run, rules }.carry_on(None)
}

pub fn advance(
    roster: &'static Hosts,
    rules: &'static Rules,
    cwd: &Path,
    args: &[String],
) -> Outcome {
    if args.iter().any(|arg| arg == "--approved") {
        if let (Some(session), Ok(settings)) = (calling_session()?, Settings::load(cwd)) {
            if Launcher::new(roster, &settings)?.in_background(&session)? {
                return Err(FROM_THE_BACKGROUND.to_string().into());
            }
        }
    }
    transition::advance(rules, cwd, args)
}

impl Ticket<'_> {
    fn state(&self) -> Result<Value, String> {
        let runs = self.run.workflow.settings.runs()?;
        match runs::saved(&runs, self.run.name)? {
            None => Ok(Value::Null),
            Some((Kind::Ticket, state)) => Ok(state),
            Some((Kind::Spec, _)) => Err(format!(
                "{0} is a spec with several tickets: run `jig implement-spec {0}`",
                self.run.name
            )),
        }
    }

    fn carry_on(&self, answer: Option<Answer>) -> Outcome {
        if self.state()?["finished"].is_string() {
            return Ok(finished(self.run.name));
        }
        let launcher = &self.run.workflow.launcher;
        let Some(here) = launcher.session_here(self.run.workflow.named)? else {
            if answer.is_some() {
                return Err(format!(
                    "in a terminal you answer in the stage's own conversation: run `jig implement {}` to open it",
                    self.run.name
                )
                .into());
            }
            return self.in_terminal();
        };
        if launcher.in_background(&here.1)? {
            return Err(FROM_THE_BACKGROUND.to_string().into());
        }
        self.in_session(&here, answer)
    }

    fn in_terminal(&self) -> Outcome {
        loop {
            let state = self.state()?;
            if state["finished"].is_string() {
                return Ok(finished(self.run.name));
            }
            self.stops_here(&state, None)?;
            let ask = self.ask(&state, How::Terminal)?;
            self.ready(&state)?;
            let closed = self.run.open(&self.work(&state, &ask));
            let now = self.state()?;
            let ended = |state: &Value| names(state, "ended_sessions").len();
            if !now["finished"].is_string() && ended(&now) <= ended(&state) {
                return closed;
            }
        }
    }

    fn in_session(&self, (host, session): &Session, answer: Option<Answer>) -> Outcome {
        let state = self.state()?;
        self.stops_here(&state, Some(host.name()))?;
        let name = self.run.name;
        let early = stage_of(phase_of(&state)) == "A";
        let is_over = over(&state).contains(&session.as_str());
        if early && is_over {
            return Err(format!(
                "this session's stage is over, and the {} phase needs a conversation with you: run `jig implement {name}` in a terminal or in a fresh session",
                phase_of(&state)
            )
            .into());
        }
        let works_here = !is_over && names(&state, "sessions").contains(&session.as_str());
        if !early && !works_here {
            return self.relay(answer);
        }
        if answer.is_some() {
            return Err(format!(
                "nothing waits for `jig implement`: this conversation works the {} phase itself, so the answer is given here",
                phase_of(&state)
            )
            .into());
        }
        let ask = self.ask(&state, How::Here)?;
        self.ready(&state)?;
        self.run.open(&self.work(&state, &ask))
    }

    fn stops_here(&self, state: &Value, chosen: Option<&str>) -> Result<(), String> {
        let owner = state["owner"]["host"].as_str();
        let host = self.run.workflow.named.or(chosen).or(owner);
        let late = place_of(phase_of(state)) >= place_of("review");
        if !late || host != Some(self.rules.stops_at_review) {
            return Ok(());
        }
        Err(format!(
            "{}. Carry on with: jig implement --host {} {}",
            self.rules.why_it_stops, self.rules.usual, self.run.name
        ))
    }

    fn ready(&self, state: &Value) -> Result<(), String> {
        let settings = &self.run.workflow.settings;
        if stage_of(phase_of(state)) == "D" {
            settings.has_worker()?;
        }
        if phase_of(state) == "retro" {
            check_transcripts(&settings.main, self.run.name)?;
        }
        Ok(())
    }

    fn folder(&self, state: &Value) -> PathBuf {
        let worktree = state["owner"]["worktree"].as_str().map(PathBuf::from);
        let main = &self.run.workflow.settings.main;
        worktree
            .filter(|folder| folder.is_dir())
            .unwrap_or_else(|| main.clone())
    }

    fn work<'b>(&'b self, state: &'b Value, ask: &'b Ask) -> InRun<'b> {
        let next = state["next_host"].as_str();
        InRun {
            usual: next.or(state["owner"]["host"].as_str()),
            any_role: true,
            over: over(state),
            ..self.run.opening(ask)
        }
    }
}
