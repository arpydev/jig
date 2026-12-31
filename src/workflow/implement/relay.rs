use super::texts::How;
use super::{phase_of, Answer, Ticket};
use crate::cli::{Failure, Outcome};
use crate::gate::waiting_phase;
use crate::launch::{Ask, InRun, Launch, Message, Turn, INTERRUPTED};
use crate::transition::{advance_for, WAITS};
use crate::workflow::run::{finished, names};
use serde_json::Value;

enum Next<'a> {
    Approve(&'a str, bool),
    Tell(String, Option<&'a str>),
    Report,
}

fn half_moved(state: &Value) -> Option<&str> {
    let checkpoint = &state["checkpoint"];
    let phase = checkpoint["phase"].as_str()?;
    (checkpoint["status"] == "approved" && phase != phase_of(state)).then_some(phase)
}

fn again(ask: &Ask, launch: &Launch) -> String {
    format!("{INTERRUPTED}\n\n{}{}", ask.text, launch.last_answer())
}

const MOVED: &str =
    "the run has moved on from the question these words answer, so they were not sent";

fn page<'a>(answer: Option<&Answer<'a>>) -> Option<&'a Message> {
    match answer {
        Some(Answer::Page(message)) => Some(message),
        _ => None,
    }
}

fn reply<'b>(ask: &Ask, launch: &Launch, message: &Message) -> Result<Next<'b>, String> {
    if message.launch != launch.id || launch.turn != Some(message.turn) {
        return Err(MOVED.to_string());
    }
    let words = format!("My answer:\n{}", message.words);
    if launch.result.is_some() {
        return Ok(Next::Tell(words, None));
    }
    Ok(Next::Tell(
        format!("{}\n\n{words}", again(ask, launch)),
        None,
    ))
}

pub type Report<'a> = fn(&Ticket<'a>, &Value, &str) -> Result<String, String>;

impl<'a> Ticket<'a> {
    pub fn relay(&self, mut answer: Option<Answer>, report: Report<'a>) -> Outcome {
        let mut said = String::new();
        loop {
            let state = self.state()?;
            let ask = self.ask(&state, How::Background)?;
            let launcher = &self.run.workflow.launcher;
            if state["finished"].is_string() {
                launcher.end_all(&ask)?;
                return Ok(format!("{said}\n\n{}", finished(self.run.name)));
            }
            let work = self.work(&state, &ask);
            let open = launcher.stage_open(&work)?;
            let Some(launch) = open else {
                if page(answer.as_ref()).is_some() {
                    return Err(MOVED.to_string().into());
                }
                if answer.is_some() {
                    return Err(self.nothing_waits().into());
                }
                said = self.begin(&state, &work)?;
                self.stop_if_taken_over(&state, &self.state()?)?;
                continue;
            };
            let message = page(answer.as_ref()).map(|message| message.id.as_str());
            match self.next(&state, &ask, &launch, answer.take())? {
                Next::Approve(phase, yes) => self.approve(&state, &launch, phase, yes)?,
                Next::Tell(words, answer) => {
                    self.runs_in_background(&launch.host)?;
                    self.ready(&state)?;
                    let turn = Turn {
                        ask: &ask,
                        words: &words,
                        answer,
                        message,
                    };
                    said = launcher.next_turn(&launch, &turn)?;
                    self.stop_if_taken_over(&state, &self.state()?)?;
                }
                Next::Report => {
                    let result = launch.result.as_deref().unwrap_or_default();
                    return Ok(report(self, &state, result)?);
                }
            }
        }
    }

    fn nothing_waits(&self) -> String {
        format!(
            "nothing waits for an answer in run {0}: `jig implement {0}` carries it on",
            self.run.name
        )
    }

    fn runs_in_background(&self, host: &str) -> Result<(), String> {
        if self.run.workflow.launcher.host(host)?.works_in_background() {
            return Ok(());
        }
        Err(format!(
            "{host} can't run a stage in the background: run `jig implement {}` in a terminal",
            self.run.name
        ))
    }

    fn begin(&self, state: &Value, work: &InRun) -> Outcome {
        let host = work.named.or(work.usual).unwrap_or(self.rules.usual);
        self.runs_in_background(host)?;
        self.ready(state)?;
        let work = InRun {
            usual: Some(host),
            over: work.over.clone(),
            ..*work
        };
        self.run.workflow.launcher.begin(&work)
    }

    fn next<'b>(
        &self,
        state: &'b Value,
        ask: &Ask,
        launch: &Launch,
        answer: Option<Answer<'b>>,
    ) -> Result<Next<'b>, String> {
        if let (Some(message), None) = (page(answer.as_ref()), half_moved(state)) {
            return reply(ask, launch, message);
        }
        if launch.result.is_none() {
            return match answer {
                None => Ok(Next::Tell(again(ask, launch), None)),
                Some(Answer::Say(text)) if launch.said.as_deref() == Some(text) => {
                    Ok(Next::Tell(again(ask, launch), None))
                }
                Some(_) => Err(self.nothing_waits()),
            };
        }
        let waiting = waiting_phase(state)?;
        match (answer, half_moved(state)) {
            (Some(Answer::Say(_) | Answer::Page(_)), Some(phase)) => Err(format!(
                "your yes to the {phase} phase is saved, and the move isn't finished: run `jig implement {0}` first. If that is refused as well, the developer finishes it with `jig implement {0}` in a terminal, where the stage can be told what to do",
                self.run.name
            )),
            (_, Some(phase)) => Ok(Next::Approve(phase, false)),
            (Some(Answer::Page(message)), None) => reply(ask, launch, message),
            (Some(Answer::Yes(phase)), None) => self.yes(state, waiting, phase),
            (Some(Answer::Say(text)), None) => {
                Ok(Next::Tell(format!("My answer: {text}"), Some(text)))
            }
            (None, None) if waiting.is_none() && launch.ask.phase != ask.phase => {
                let phase = phase_of(state);
                Ok(Next::Tell(format!("The run is at the {phase} phase now. Do that phase by the same rules, and don't repeat anything already done."), None))
            }
            (None, None) => Ok(Next::Report),
        }
    }

    fn yes<'b>(
        &self,
        state: &Value,
        waiting: Option<&str>,
        phase: &'b str,
    ) -> Result<Next<'b>, String> {
        let name = self.run.name;
        match waiting {
            Some(waits) if waits == phase => Ok(Next::Approve(phase, true)),
            Some(waits) => Err(format!(
                "run {name} waits for a yes to the {waits} phase, not to {phase}"
            )),
            None if phase_of(state) == "verify" && phase == "retro" => {
                Ok(Next::Approve(phase, true))
            }
            None => Err(self.nothing_waits()),
        }
    }

    fn approve(
        &self,
        state: &Value,
        launch: &Launch,
        phase: &str,
        yes: bool,
    ) -> Result<(), Failure> {
        let mut args = vec![self.run.name, phase];
        args.extend(names(&state["checkpoint"], "with"));
        args.extend(yes.then_some("--approved"));
        let args: Vec<String> = args.into_iter().map(str::to_string).collect();
        let session = launch.session_id();
        let settings = &self.run.workflow.settings;
        match advance_for(self.rules, settings, &self.folder(state), session, &args) {
            Err(Failure::Stopped(WAITS, _)) if !yes => Ok(()),
            moved => moved,
        }
    }
}
