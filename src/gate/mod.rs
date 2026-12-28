use crate::cli::{Command, Failure, Outcome};
use crate::repo::Settings;
use crate::runs::{self, Kind, PHASES};
use crate::status::Status;
use crate::transition::WAITS;
use serde_json::Value;
use std::path::Path;

pub const COMMAND: Command = Command {
    name: "gate",
    args: "<run>",
    about: "Says whether a run waits for the developer's yes, and exits 3 while it does. It never gives the yes.",
    run,
};

pub fn waiting_phase(state: &Value) -> Result<Option<&'static str>, String> {
    let checkpoint = &state["checkpoint"];
    if checkpoint.is_null() || state["finished"].is_string() {
        return Ok(None);
    }
    let phase = PHASES.iter().find(|phase| checkpoint["phase"] == **phase);
    match (checkpoint["status"].as_str(), phase) {
        (Some("waiting"), Some(phase)) => Ok(Some(phase)),
        (Some("approved"), Some(_)) => Ok(None),
        _ => Err(format!(
            "the run's saved checkpoint is not one this jig can read: {checkpoint}"
        )),
    }
}

fn question(state: &Value, approval: &Value) -> Option<String> {
    let Some(ticket) = approval["ticket"].as_str() else {
        return Some("the developer's yes to mark the PR ready".to_string());
    };
    let given = state["tickets"][ticket]["approval"]["given"] == true;
    (!given).then(|| format!("the developer's yes to merge ticket {ticket}"))
}

pub fn unanswered<'a>(
    state: &'a Value,
    shown: &'a Value,
) -> impl Iterator<Item = (&'a Value, String)> {
    let approvals = shown["approvals"].as_array().into_iter().flatten();
    approvals.filter_map(move |approval| Some((approval, question(state, approval)?)))
}

fn run(cwd: &Path, args: &[String]) -> Outcome {
    let [run] = args else {
        return Err(Failure::Usage);
    };
    let (kind, state) = runs::find(&Settings::load(cwd)?.runs()?, run)?;
    let waits: Vec<String> = match kind {
        Kind::Ticket => waiting_phase(&state)?
            .map(|phase| format!("starting the {phase} phase needs the developer's yes"))
            .into_iter()
            .collect(),
        Kind::Spec => {
            let shown = Status::read(cwd, run, true)?.json();
            unanswered(&state, &shown)
                .map(|(_, question)| question)
                .collect()
        }
    };
    if waits.is_empty() {
        return Ok(format!("Nothing waits for the developer in run {run}.\n"));
    }
    let lines = waits.iter().map(|wait| format!("Waiting: {wait}.\n"));
    Err(Failure::Answered {
        code: WAITS,
        out: lines.collect(),
        message: String::new(),
    })
}
