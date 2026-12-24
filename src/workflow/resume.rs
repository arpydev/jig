use super::implement;
use super::run::{finished, Run};
use crate::cli::Outcome;
use crate::launch::Hosts;
use crate::runs::{self, Kind};
use crate::schedule::is_finished;
use crate::transition::Hosts as Rules;
use std::path::Path;

pub const ARGS: &str = "[--host <host>] <run>";
pub const ABOUT: &str =
    "Carries on whatever a run was doing: reopens a session that was cut off, or opens the next one.";

pub fn run(roster: &'static Hosts, rules: &'static Rules, cwd: &Path, args: &[String]) -> Outcome {
    let run = Run::named_in(roster, cwd, args)?;
    match runs::find(&run.workflow.settings.runs()?, run.name)? {
        (Kind::Spec, state) if is_finished(&state) => Ok(finished(run.name)),
        (Kind::Ticket, state) if state["finished"].is_string() => Ok(finished(run.name)),
        (Kind::Spec, _) => run.spec(true),
        (Kind::Ticket, _) => implement::resume(run, rules),
    }
}
