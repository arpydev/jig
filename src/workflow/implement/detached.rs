use super::{phase_of, stops_here, Answer, Ticket};
use crate::cli::Outcome;
use crate::launch::{Launch, Message};
use crate::runs::stage_of;
use crate::status;
use serde_json::Value;

use super::texts::How;

pub(super) fn other_holder(state: &Value, open: Option<&Launch>) -> Option<String> {
    let reopens = open.map(Launch::session_id);
    let mut held = status::live_sessions(state).into_iter();
    let other = held.find(|held| reopens != Some(held));
    other.map(ToString::to_string)
}

impl Ticket<'_> {
    pub fn detached(&self, message: Option<&Message>) -> Outcome {
        let state = self.state()?;
        if state["finished"].is_string() && message.is_none() {
            return self.finished();
        }
        self.needs_no_conversation(&state)?;
        stops_here(&self.run, self.rules, &state, None)?;
        self.held_elsewhere(&state)?;
        self.relay(message.map(Answer::Page), Ticket::report_to_developer)
    }

    fn needs_no_conversation(&self, state: &Value) -> Result<(), String> {
        let phase = phase_of(state);
        if stage_of(phase) != "A" {
            return Ok(());
        }
        Err(format!(
            "the {phase} phase of {0} needs a conversation with you, so no stage runs in the background: run `jig implement {0}` in a terminal",
            self.name()
        ))
    }

    fn held_elsewhere(&self, state: &Value) -> Result<(), String> {
        let ask = self.ask(state, How::Background)?;
        let open = self.launcher().stage_open(&self.work(state, &ask))?;
        let Some(other) = other_holder(state, open.as_ref()) else {
            return Ok(());
        };
        Err(format!(
            "run {0} is held by session {other}, which hasn't ended its stage and which jig can't reopen: finish it there, or run `jig implement {0}` in a terminal",
            self.name()
        ))
    }
}
