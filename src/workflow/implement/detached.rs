use super::{phase_of, stops_here, Ticket};
use crate::cli::Outcome;
use crate::launch::STAGE;
use crate::runs::stage_of;
use crate::status::live_sessions;
use serde_json::Value;

use super::texts::How;

impl Ticket<'_> {
    pub fn detached(&self) -> Outcome {
        let state = self.state()?;
        if state["finished"].is_string() {
            return self.finished();
        }
        self.needs_no_conversation(&state)?;
        stops_here(&self.run, self.rules, &state, None)?;
        self.held_elsewhere(&state)?;
        self.relay(None, Ticket::report_to_developer)
    }

    fn needs_no_conversation(&self, state: &Value) -> Result<(), String> {
        let phase = phase_of(state);
        if stage_of(phase) != "A" {
            return Ok(());
        }
        Err(format!(
            "the {phase} phase of {0} needs a conversation with you, so no {STAGE} stage runs in the background: run `jig {STAGE} {0}` in a terminal",
            self.run.name
        ))
    }

    fn held_elsewhere(&self, state: &Value) -> Result<(), String> {
        let ask = self.ask(state, How::Background)?;
        let open = self
            .run
            .workflow
            .launcher
            .stage_open(&self.work(state, &ask))?;
        let reopens = open.map(|launch| launch.session.unwrap_or(launch.id));
        let mut held = live_sessions(state).into_iter();
        let Some(other) = held.find(|held| reopens.as_deref() != Some(held)) else {
            return Ok(());
        };
        Err(format!(
            "run {0} is held by session {other}, which hasn't ended its stage and which jig can't reopen: finish it there, or run `jig {STAGE} {0}` in a terminal",
            self.run.name
        ))
    }
}
