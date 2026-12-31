mod detached;
mod outward;
mod relay;
mod texts;
mod words;

pub use words::{takes, Question, Takes, MOVED};

use super::retro::check_transcripts;
use super::run::{finished, names, Run};
use super::Workflow;
use crate::cli::{Failure, Outcome};
use crate::launch::{parse, Ask, Delivery, Hosts, InRun, Launcher, Message, Session};
use crate::repo::Settings;
use crate::runs::{self, calling_session, place_of, stage_of, Kind, PHASES};
use crate::transition::{self, HostRules};
use serde_json::Value;
use std::path::{Path, PathBuf};
use texts::How;

pub const ARGS: &str = "[--host <host>] <ticket> [--approved <phase> | --say \"<answer>\"]";
pub const ABOUT: &str = "Carries one ticket from grill to retro, each stage in a fresh session: opened one after another in a terminal, or run in the background from a running session. Stops for your yes at each checkpoint; --approved passes on your yes to a phase, --say any other answer.";

const ONLY_TYPED: &str = "`override no-review` counts only as the developer types it, so --say can't pass it on: they type it in this conversation, and `~/.jig/bin/jig triage <ticket>` is run here";
const ONLY_THE_PAGE: &str = "words sent from the page can't be passed on by an agent's session: the developer sends them on the page";
const FROM_THE_BACKGROUND: &str = "this session runs a stage in the background, so it can't pass on the developer's yes or start another stage: end the turn with your report, and they answer in the conversation they started the ticket in";

pub enum Answer<'a> {
    Yes(&'a str),
    Say(&'a str),
    Page(&'a Message),
}

pub struct Ticket<'a> {
    run: Run<'a>,
    rules: &'static HostRules,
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
    let link = ticket.trim_start_matches('#').split(['#', '?']).next();
    let last = link.map(|link| link.trim_end_matches('/').rsplit('/').next());
    last.flatten().unwrap_or_default()
}

pub fn run(
    roster: &'static Hosts,
    rules: &'static HostRules,
    cwd: &Path,
    args: &[String],
) -> Outcome {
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
    if matches!(answer, Some(Answer::Say(text)) if skips_the_review(text)) {
        return Err(ONLY_TYPED.to_string().into());
    }
    let workflow = Workflow::load(roster, cwd, options.get("host").copied())?;
    let run = Run {
        workflow,
        name: named_by(ticket),
    };
    Ticket { run, rules }.carry_on(answer)
}

fn skips_the_review(text: &str) -> bool {
    let asked = crate::policy::overrides(text);
    asked
        .iter()
        .any(|(name, _)| crate::transition::triage_answers(name))
}

fn not_from_the_background(launcher: &Launcher, session: &str) -> Result<(), String> {
    if launcher.in_background(session)? {
        return Err(FROM_THE_BACKGROUND.to_string());
    }
    Ok(())
}

pub fn resume(run: Run, rules: &'static HostRules) -> Outcome {
    Ticket { run, rules }.carry_on(None)
}

pub fn resume_detached(run: Run, rules: &'static HostRules) -> Outcome {
    if let Some(session) = calling_session()? {
        not_from_the_background(&run.workflow.launcher, &session)?;
    }
    Ticket { run, rules }.detached(None)
}

pub fn send(run: Run, rules: &'static HostRules, id: &str) -> Outcome {
    if calling_session()?.is_some() {
        return Err(ONLY_THE_PAGE.to_string().into());
    }
    let ticket = Ticket { run, rules };
    let launcher = ticket.launcher();
    let message = launcher.message(id)?;
    if message.delivery != Delivery::Sent {
        return Err(format!("message {id} was already passed on").into());
    }
    let sent = ticket
        .takes_reply(&message)
        .map_err(Failure::from)
        .and_then(|()| ticket.detached(Some(&message)));
    if sent.is_err() {
        launcher.refuse(id)?;
    }
    sent
}

pub fn advance(
    roster: &'static Hosts,
    rules: &'static HostRules,
    cwd: &Path,
    args: &[String],
) -> Outcome {
    if args.iter().any(|arg| arg == "--approved") {
        if let (Some(session), Ok(settings)) = (calling_session()?, Settings::load(cwd)) {
            not_from_the_background(&Launcher::new(roster, &settings)?, &session)?;
        }
    }
    transition::advance(rules, cwd, args)
}

pub fn stops_here(
    run: &Run,
    rules: &HostRules,
    state: &Value,
    chosen: Option<&str>,
) -> Result<(), String> {
    let owner = state["owner"]["host"].as_str();
    let host = run.workflow.named.or(chosen).or(owner);
    let late = place_of(phase_of(state)) >= place_of("review");
    if !late || host != Some(rules.stops_at_review) {
        return Ok(());
    }
    Err(format!(
        "{}. Carry on with: jig implement --host {} {}",
        rules.why_it_stops, rules.usual, run.name
    ))
}

impl Ticket<'_> {
    fn name(&self) -> &str {
        self.run.name
    }

    fn launcher(&self) -> &Launcher {
        &self.run.workflow.launcher
    }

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
            return self.finished();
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
        not_from_the_background(launcher, &here.1)?;
        self.in_session(&here, answer)
    }

    fn finished(&self) -> Outcome {
        let name = self.run.name;
        let report = self.run.workflow.launcher.last_report(name, "retro")?;
        let report = report.map_or_else(String::new, |report| format!("{report}\n\n"));
        Ok(report + &finished(name))
    }

    fn in_terminal(&self) -> Outcome {
        loop {
            let state = self.state()?;
            if state["finished"].is_string() {
                return self.finished();
            }
            stops_here(&self.run, self.rules, &state, None)?;
            let ask = self.ask(&state, How::Terminal)?;
            self.ready(&state)?;
            let closed = self.run.open(&self.work(&state, &ask));
            let now = self.state()?;
            self.stop_if_taken_over(&state, &now)?;
            let ended = |state: &Value| names(state, "ended_sessions").len();
            if !now["finished"].is_string() && ended(&now) <= ended(&state) {
                return closed;
            }
        }
    }

    fn stop_if_taken_over(&self, before: &Value, now: &Value) -> Result<(), String> {
        let already = names(before, "taken_over");
        let mut taken = names(now, "taken_over");
        taken.retain(|session| !already.contains(session));
        let launcher = &self.run.workflow.launcher;
        if now["finished"].is_string() || taken.is_empty() || !launcher.opened_one_of(&taken)? {
            return Ok(());
        }
        Err(format!(
            "another session took over run {0} from this stage's session, so nothing more is opened here: carry it on in that session",
            self.run.name
        ))
    }

    fn in_session(&self, (host, session): &Session, answer: Option<Answer>) -> Outcome {
        let state = self.state()?;
        stops_here(&self.run, self.rules, &state, Some(host.name()))?;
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
            return self.relay(answer, Ticket::report);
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

    fn ready(&self, state: &Value) -> Result<(), String> {
        let settings = &self.run.workflow.settings;
        if matches!(stage_of(phase_of(state)), "C" | "D") {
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
