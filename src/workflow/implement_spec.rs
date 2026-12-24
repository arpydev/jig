use super::run::{finished, Run};
use crate::cli::Outcome;
use crate::launch::Hosts;
use crate::runs::{self, Kind};
use crate::schedule::is_finished;
use std::path::Path;

pub const ARGS: &str = "[--host <host>] <spec>";
pub const ABOUT: &str =
    "Builds a spec's tickets, or carries its run on, in this terminal or the running session.";

pub fn run(roster: &'static Hosts, cwd: &Path, args: &[String]) -> Outcome {
    let run = Run::named_in(roster, cwd, args)?;
    let name = run.name;
    match runs::saved(&run.workflow.settings.runs()?, name)? {
        Some((Kind::Ticket, _)) => {
            let problem =
                format!("{name} is a single-ticket run: `jig resume {name}` carries it on");
            Err(problem.into())
        }
        Some((Kind::Spec, state)) if is_finished(&state) => Ok(finished(name)),
        _ => run.spec(false),
    }
}
