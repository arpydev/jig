use crate::cli::{Failure, Outcome};
use crate::launch::Hosts;
use crate::workflow::{self, Workflow};
use std::path::Path;

pub const ARGS: &str = "[--host <host>] \"<idea>\" | --resume <launch>";
pub const ABOUT: &str =
    "Starts a grill in this terminal, or in the running session it is called from.";
pub const ROLE: &str = "grill";

const IDEA: &str = "The idea, word for word, is the rest of this message:\n\n";

fn brief(workflow: &Workflow, words: &[&str]) -> Result<String, Failure> {
    let [idea] = words else {
        return Err(Failure::Usage);
    };
    let request = "Grill me about the idea below, in this conversation.";
    let text = workflow.follow(request, "grilling", &["grill"])?;
    Ok(format!(
        "{text}End with the understanding we agreed. Don't create or publish a ticket: that is a separate step I ask for.\n\n{IDEA}{idea}"
    ))
}

pub fn idea(brief: &str) -> Option<&str> {
    brief.split_once(IDEA).map(|(_, idea)| idea)
}

pub fn run(roster: &'static Hosts, cwd: &Path, args: &[String]) -> Outcome {
    workflow::open(roster, cwd, args, ROLE, brief)
}
