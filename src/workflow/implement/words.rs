use super::detached::other_holder;
use super::texts::How;
use super::{phase_of, relay, Ticket};
use crate::launch::Hosts;
use crate::launch::{Launch, Message, Mode};
use crate::runs::{self, stage_of, Kind};
use crate::transition::HostRules;
use crate::workflow::run::Run;
use crate::workflow::Workflow;
use serde_json::Value;
use std::path::Path;

pub const MOVED: &str =
    "the run has moved on from the question these words answer, so they were not sent";

pub struct Question {
    pub launch: String,
    pub turn: u64,
    pub session: String,
}

impl Question {
    pub fn of(launch: &Launch) -> Question {
        Question {
            launch: launch.id.clone(),
            turn: launch.turn.unwrap_or(0),
            session: launch.session_id().to_string(),
        }
    }

    pub fn is_answered_by(&self, message: &Message) -> Result<(), String> {
        if message.launch == self.launch && message.turn == self.turn {
            return Ok(());
        }
        Err(MOVED.to_string())
    }
}

pub enum Takes {
    Reply(Question),
    Interject(Question),
    No { why: String, command: String },
}

pub fn takes(
    roster: &'static Hosts,
    rules: &'static HostRules,
    checkout: &Path,
    name: &str,
) -> Result<Takes, String> {
    let workflow = Workflow::load(roster, checkout, None)?;
    let run = Run { workflow, name };
    Ticket { run, rules }.takes()
}

impl Ticket<'_> {
    fn takes(&self) -> Result<Takes, String> {
        let name = self.name();
        let no = |why: String, command: &str| Takes::No {
            why,
            command: format!("jig {command} {name}"),
        };
        let runs = self.run.workflow.settings.runs()?;
        if matches!(runs::saved(&runs, name)?, Some((Kind::Spec, _))) {
            let why = format!("{name} is a spec run, which has no session that takes words");
            return Ok(no(why, "resume"));
        }
        let state = self.state()?;
        let launch = match self.session_to_answer(&state)? {
            Ok(launch) => launch,
            Err(why) => return Ok(no(why, "implement")),
        };
        let question = Question::of(&launch);
        if self.launcher().busy(&launch).is_none() {
            return Ok(Takes::Reply(question));
        }
        if launch.turn.is_none() {
            let why = format!("the running stage of {name} was started by an older `jig`");
            return Ok(no(why, "implement"));
        }
        Ok(Takes::Interject(question))
    }

    fn session_to_answer(&self, state: &Value) -> Result<Result<Launch, String>, String> {
        let name = self.name();
        if state["finished"].is_string() {
            return Ok(Err(format!("run {name} is finished")));
        }
        let phase = phase_of(state);
        if stage_of(phase) == "A" {
            let why = format!("the {phase} phase of {name} needs a conversation with you");
            return Ok(Err(why));
        }
        if let Some(phase) = relay::half_moved(state) {
            return Ok(Err(format!(
                "your yes to the {phase} phase is saved, and the move of {name} isn't finished"
            )));
        }
        let ask = self.ask(state, How::Background)?;
        let launcher = self.launcher();
        let open = launcher.stage_open(&self.work(state, &ask))?;
        if let Some(other) = other_holder(state, open.as_ref()) {
            return Ok(Err(format!(
                "run {name} is held by session {other}, which jig didn't start in the background"
            )));
        }
        let Some(launch) = open else {
            return Ok(Err(format!("run {name} has no session to answer")));
        };
        if launch.ask.mode != Mode::Background {
            return Ok(Err(format!("this stage of {name} runs in a terminal")));
        }
        let host = launcher.host(&launch.host)?;
        if host.input_line(&launch, "").is_none() {
            return Ok(Err(format!("{} can't take words sent to it", launch.host)));
        }
        if launch.folder_is_gone() {
            let gone = launch.ask.worktree.display();
            return Ok(Err(format!("{gone} is gone")));
        }
        Ok(Ok(launch))
    }

    pub(super) fn takes_reply(&self, message: &Message) -> Result<(), String> {
        match self.takes()? {
            Takes::No { why, command } => Err(format!("{why}: run `{command}` in a terminal")),
            Takes::Reply(question) => question.is_answered_by(message),
            Takes::Interject(question) => {
                question.is_answered_by(message)?;
                Err(format!(
                    "the stage of run {} is running, so these words weren't sent as a reply",
                    self.name()
                ))
            }
        }
    }
}
