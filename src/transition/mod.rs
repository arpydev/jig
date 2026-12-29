mod advance;
mod approval;
mod checks;
mod diagram;
mod ended;
mod integration;
mod merge;
mod proof;
mod proved;
mod report;
mod rules;
mod triage;

pub use advance::{for_session as advance_for, HostRules, WAITS};
pub use advance::{free, FREE_ABOUT, FREE_ARGS};
pub use advance::{run as advance, ABOUT as ADVANCE_ABOUT, ARGS as ADVANCE_ARGS};
pub use approval::waits_for_yes;
pub use checks::{git, COMMAND as CHECKS};
pub(crate) use diagram::Branch;
pub use ended::COMMAND as ENDED;
pub use merge::COMMAND as MERGE;
pub use proved::Proved;
pub use report::COMMAND as REPORT;
pub use triage::{answers as triage_answers, COMMAND as TRIAGE};
pub(crate) use triage::{body_contains, require as review_disclosures};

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

pub struct PullRequest {
    pub state: String,
    pub head: String,
}

impl PullRequest {
    pub fn is(&self, states: &[&str]) -> bool {
        states.contains(&self.state.as_str())
    }
}

pub(crate) struct PublishedPr {
    pub number: u64,
    pub state: String,
    pub body: String,
}

pub(crate) fn published_pr(
    repo: &Path,
    ticket: &str,
    branch: Option<&str>,
) -> Result<Option<PublishedPr>, String> {
    let asked: Vec<_> = ["pr-details", ticket].into_iter().chain(branch).collect();
    let found = python(repo, "implement", "scripts/for_jig.py", &asked)?;
    let pr: Value = serde_json::from_str(&found)
        .map_err(|why| format!("couldn't read the PR description: {why}"))?;
    if pr.is_null() {
        return Ok(None);
    }
    let bad = "the PR description response is missing its number, state or body";
    Ok(Some(PublishedPr {
        number: pr["number"].as_u64().ok_or(bad)?,
        state: pr["state"].as_str().ok_or(bad)?.into(),
        body: pr["body"].as_str().ok_or(bad)?.into(),
    }))
}

pub fn pull_request(
    repo: &Path,
    ticket: &str,
    branch: Option<&str>,
) -> Result<Option<PullRequest>, String> {
    let asked: Vec<&str> = ["pr", ticket].into_iter().chain(branch).collect();
    let found = python(repo, "implement", "scripts/for_jig.py", &asked)?;
    let mut words = found.split_whitespace().map(str::to_string);
    Ok(words.next().map(|state| PullRequest {
        state,
        head: words.next().unwrap_or_default(),
    }))
}

fn in_file_name(id: &str) -> String {
    id.replace(|c| !in_run_name(c), "-")
}
