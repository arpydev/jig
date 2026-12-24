mod advance;
mod approval;
mod checks;
mod diagram;
mod integration;
mod merge;
mod proof;
mod report;
mod rules;

pub use advance::{for_session as advance_for, Hosts, WAITS};
pub use advance::{run as advance, ABOUT as ADVANCE_ABOUT, ARGS as ADVANCE_ARGS};
pub use checks::COMMAND as CHECKS;
pub use merge::COMMAND as MERGE;
pub use report::COMMAND as REPORT;

use crate::repo::helper;
use crate::runs::in_run_name;
use serde_json::Value;
use std::path::Path;
use std::process::Command;

const MAX_FIXES: u64 = 2;

fn ticket<'a>(state: &'a Value, run: &str, id: &str) -> Result<&'a Value, String> {
    state["tickets"]
        .get(id)
        .ok_or_else(|| format!("no ticket {id} in run {run}"))
}

fn python(repo: &Path, skill: &str, script: &str, args: &[&str]) -> Result<String, String> {
    let output = Command::new("python3")
        .arg(helper(skill, script))
        .args(args)
        .arg("--repo")
        .arg(repo)
        .output()
        .map_err(|e| format!("can't run python3: {e}"))?;
    if output.status.success() {
        return Ok(String::from_utf8_lossy(&output.stdout).trim().to_string());
    }
    let why = String::from_utf8_lossy(&output.stderr);
    Err(format!("{script} couldn't answer: {}", why.trim()))
}

pub fn pull_request(repo: &Path, ticket: &str) -> Result<String, String> {
    python(repo, "implement", "scripts/for_jig.py", &["pr", ticket])
}

fn in_file_name(id: &str) -> String {
    id.replace(|c| !in_run_name(c), "-")
}
