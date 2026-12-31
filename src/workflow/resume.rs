use super::implement;
use super::run::{finished, Run};
use crate::cli::{Failure, Outcome};
use crate::launch::Hosts;
use crate::runs::{self, Kind};
use crate::schedule::is_finished;
use crate::transition::HostRules;
use std::path::Path;

pub const ARGS: &str = "[--background [--answer <message>]] [--host <host>] <run>";
pub const ABOUT: &str =
    "Carries on whatever a run was doing: reopens a session that was cut off, or opens the next one. --background runs a ticket's next stage with no terminal and prints its report.";

const BACKGROUND: &str = "--background";
const ANSWER: &str = "--answer";

fn answer_in(args: &mut Vec<String>) -> Result<Option<String>, Failure> {
    let mut named = args.iter().take_while(|arg| *arg != "--");
    let Some(at) = named.position(|arg| arg == ANSWER) else {
        return Ok(None);
    };
    if at + 1 >= args.len() {
        return Err(Failure::Usage);
    }
    Ok(args.drain(at..=at + 1).nth(1))
}

pub fn run(
    roster: &'static Hosts,
    rules: &'static HostRules,
    cwd: &Path,
    args: &[String],
) -> Outcome {
    let named = args.iter().take_while(|arg| *arg != "--");
    let flag = named.clone().position(|arg| arg == BACKGROUND);
    let mut args = args.to_vec();
    if let Some(at) = flag {
        args.remove(at);
    }
    let message = answer_in(&mut args)?;
    if message.is_some() && flag.is_none() {
        return Err(Failure::Usage);
    }
    let run = Run::named_in(roster, cwd, &args)?;
    match runs::find(&run.workflow.settings.runs()?, run.name)? {
        (Kind::Spec, state) if is_finished(&state) => Ok(finished(run.name)),
        (Kind::Spec, _) if flag.is_some() => Err(format!(
            "{0} is a spec run, which can't resume in the background: run `jig resume {0}` in a terminal",
            run.name
        )
        .into()),
        (Kind::Spec, _) => run.spec(true),
        (Kind::Ticket, _) if flag.is_some() => match message {
            Some(message) => implement::send(run, rules, &message),
            None => implement::resume_detached(run, rules),
        },
        (Kind::Ticket, _) => implement::resume(run, rules),
    }
}
