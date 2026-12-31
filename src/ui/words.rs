use super::actions::Actions;
use super::routes::Reply;
use crate::guard;
use crate::launch::{Delivery, Hosts, Launcher, Message};
use crate::repo::Settings;
use crate::transition::HostRules;
use crate::workflow::implement::{takes, Question, Takes, MOVED};
use serde_json::{json, Value};
use std::path::Path;
use std::sync::{Mutex, PoisonError};

const BUSY: &str =
    "a Resume or a reply is running, so these words weren't sent: send them once it ends";
const NOT_WAITING: &str = "those words are no longer waiting to be sent again";
const NOT_READ: &str = "not read";

static SENDING: Mutex<()> = Mutex::new(());

pub struct Words<'a> {
    pub roster: &'static Hosts,
    pub rules: &'static HostRules,
    pub checkout: &'a Path,
    pub actions: &'a Actions,
    pub run: &'a str,
}

struct Sent {
    words: String,
    launch: String,
    turn: u64,
    replaces: Option<String>,
}

impl Sent {
    fn read(body: &[u8]) -> Option<Sent> {
        let value: Value = serde_json::from_slice(body).ok()?;
        let text = |key: &str| value[key].as_str().map(ToString::to_string);
        Some(Sent {
            words: text("words").filter(|words| !words.trim().is_empty())?,
            launch: text("launch")?,
            turn: value["turn"].as_u64()?,
            replaces: text("replaces"),
        })
    }
}

fn refused(status: u16, why: &str) -> Reply {
    Reply::text(status, format!("{why}\n"))
}

fn shown(message: &Message, working: bool) -> Option<Value> {
    let state = match message.delivery {
        Delivery::Answered | Delivery::Read => return None,
        Delivery::Sent | Delivery::PassedIn if working => "on its way",
        _ => NOT_READ,
    };
    Some(json!({"id": message.id, "words": message.words, "state": state}))
}

impl Words<'_> {
    fn takes(&self) -> Result<Takes, String> {
        takes(self.roster, self.rules, self.checkout, self.run)
    }

    fn launcher(&self) -> Result<Launcher, String> {
        Launcher::new(self.roster, &Settings::load(self.checkout)?)
    }

    fn told(&self) -> Result<Reply, String> {
        let (takes, question, why, command) = match self.takes()? {
            Takes::Reply(question) => ("reply", Some(question), None, None),
            Takes::Interject(question) => ("interject", Some(question), None, None),
            Takes::No { why, command } => ("no", None, Some(why), Some(command)),
        };
        let session = question.as_ref().map(|question| question.session.clone());
        let question =
            question.map(|question| json!({"launch": question.launch, "turn": question.turn}));
        let starting = self.actions.running(self.run);
        let messages = self.launcher()?.words_of(self.run);
        let messages: Vec<Value> = messages
            .iter()
            .filter_map(|(message, working)| shown(message, *working || starting))
            .collect();
        let body = json!({"takes": takes, "question": question, "session": session, "why": why,
                          "command": command, "messages": messages});
        Ok(Reply::json(body.to_string().into_bytes()))
    }

    pub fn state(&self) -> Reply {
        self.told().unwrap_or_else(|why| refused(500, &why))
    }

    pub fn send(&self, body: &[u8]) -> Reply {
        let Some(sent) = Sent::read(body) else {
            return refused(400, "nothing to send");
        };
        match self.pass_on(&sent) {
            Ok(()) => self.state(),
            Err(why) => refused(409, &why),
        }
    }

    fn asked(&self, sent: &Sent) -> Result<(Question, bool), String> {
        let (question, reply) = match self.takes()? {
            Takes::No { why, command } => {
                return Err(format!("{why}: run `{command}` in a terminal"))
            }
            Takes::Reply(question) => (question, true),
            Takes::Interject(question) => (question, false),
        };
        if question.launch != sent.launch || question.turn != sent.turn {
            return Err(MOVED.to_string());
        }
        Ok((question, reply))
    }

    fn still_unread(&self, launcher: &Launcher, id: &str) -> Result<(), String> {
        let starting = self.actions.running(self.run);
        let unread = launcher
            .words_of(self.run)
            .iter()
            .any(|(message, working)| {
                let state = shown(message, *working || starting);
                message.id == id && state.is_some_and(|state| state["state"] == NOT_READ)
            });
        unread.then_some(()).ok_or_else(|| NOT_WAITING.to_string())
    }

    fn pass_on(&self, sent: &Sent) -> Result<(), String> {
        let _one_at_a_time = SENDING.lock().unwrap_or_else(PoisonError::into_inner);
        let (question, reply) = self.asked(sent)?;
        let launcher = self.launcher()?;
        if let Some(old) = &sent.replaces {
            self.still_unread(&launcher, old)?;
        }
        let message =
            launcher.write_words(&question.launch, question.turn, &sent.words, |message| {
                guard::receipt(&question.session, message)
            })?;
        if reply
            && !self
                .actions
                .begin(self.checkout, self.run, Some(&message.id))
        {
            launcher.forget_words(&message.id)?;
            return Err(BUSY.to_string());
        }
        match &sent.replaces {
            Some(old) => launcher.forget_words(old),
            None => Ok(()),
        }
    }
}
