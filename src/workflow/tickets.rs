use super::{Workflow, YES_FIRST};
use crate::cli::{Failure, Outcome};
use crate::launch::Hosts;
use std::path::Path;

pub const ARGS: &str = "[--host <host>] <spec> | --resume <launch>";
pub const ABOUT: &str =
    "Breaks a spec (an issue, a link or a file) into tickets, in this terminal or the running session.";

fn brief(workflow: &Workflow, words: &[&str]) -> Result<String, Failure> {
    let [spec] = words else {
        return Err(Failure::Usage);
    };
    let request = format!("Break the spec {spec} into tickets with me, in this conversation.");
    let text = workflow.follow(&request, "to-tickets", &["tickets"])?;
    Ok(text + YES_FIRST)
}

pub fn run(roster: &'static Hosts, cwd: &Path, args: &[String]) -> Outcome {
    super::open(roster, cwd, args, "tickets", brief)
}
