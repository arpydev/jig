use super::{Workflow, FRESH_AGENTS, YES_FIRST};
use crate::cli::{Failure, Outcome};
use crate::launch::Hosts;
use std::path::Path;

pub const ARGS: &str = "[--host <host>] <ref> [<spec>] | --resume <launch>";
pub const ABOUT: &str =
    "Reviews the changes since a commit, branch or tag with fresh reviewers, in this terminal or the running session.";

fn brief(workflow: &Workflow, words: &[&str]) -> Result<String, Failure> {
    let request = match words {
        [from] => format!("Review the changes since {from}."),
        [from, spec] => format!("Review the changes since {from}, against the spec {spec}."),
        _ => return Err(Failure::Usage),
    };
    let text = workflow.follow(&request, "review-change", &["review"])?;
    workflow.settings.has_worker()?;
    Ok(format!("{text}{FRESH_AGENTS}\n{YES_FIRST}"))
}

pub fn run(roster: &'static Hosts, cwd: &Path, args: &[String]) -> Outcome {
    super::open(roster, cwd, args, "review", brief)
}
