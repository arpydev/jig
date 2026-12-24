use super::asked::{Move, NOT_SIGNED_OFF, NO_PR, SKIP_DIAGRAM};
use super::Step;
use crate::repo::{quote, SKILLS_BESIDE_THE_CALLER};
use crate::runs::place_of;
use crate::transition::{diagram, python};
use serde_json::{json, Value};
use std::fs;
use std::path::Path;
use std::process::Command;

pub struct Bend {
    pub rule: &'static str,
    pub reason: String,
    pub what: String,
}

pub fn git(folder: &Path, args: &[&str]) -> Option<String> {
    let mut git = Command::new("git");
    let output = git.arg("-C").arg(folder).args(args).output();
    let output = output.ok().filter(|output| output.status.success())?;
    let said = String::from_utf8_lossy(&output.stdout);
    Some(said.trim_end().to_string())
}

fn linked_worktree(cwd: &Path, main: &Path) -> Option<(String, String)> {
    let top = fs::canonicalize(git(cwd, &["rev-parse", "--show-toplevel"])?).ok()?;
    if top == main {
        return None;
    }
    let branch = git(cwd, &["rev-parse", "--abbrev-ref", "HEAD"])?;
    Some((branch, top.to_string_lossy().into_owned()))
}

pub fn uncommitted(state: &Value) -> Result<(), String> {
    let changes = state["owner"]["worktree"].as_str().and_then(|worktree| {
        let changes = git(Path::new(worktree), &["status", "--porcelain"])?;
        (!changes.is_empty()).then_some((worktree, changes))
    });
    changes.map_or(Ok(()), |(worktree, changes)| {
        Err(format!("{worktree} has uncommitted changes, and the next session builds from the branch:\n{changes}\nCommit them, then rerun."))
    })
}

fn bent(asked: &Move, flag: &str, rule: &'static str, what: String) -> Option<Bend> {
    let reason = asked.reason(flag)?.to_string();
    Some(Bend { rule, reason, what })
}

impl Step<'_> {
    pub fn in_its_worktree(&self, state: &mut Value) -> Result<(), String> {
        if !state["owner"].is_object() {
            return Ok(());
        }
        let owner = &state["owner"];
        let branch = owner["branch"].as_str().unwrap_or_default();
        let builds_in = owner["worktree"].as_str();
        let in_retro = state["phase"] == "retro" || self.asked.phase == "retro";
        match (linked_worktree(self.cwd, &self.settings.main), builds_in) {
            (None, Some(worktree)) if !in_retro => Err(format!("this run builds on branch {branch} in {worktree}; work there, not in the main checkout. Only the retro, after the merge, runs from the main checkout.")),
            (Some((here, folder)), Some(worktree)) if folder != worktree => Err(format!("this run builds on branch {branch} in {worktree}, and this is {folder} ({here}). Work in the recorded worktree. After a handover the next host's first `start` on that branch re-records its own worktree (git won't check one branch out in two worktrees).")),
            (Some((here, folder)), None) => {
                state["owner"]["branch"] = json!(here);
                state["owner"]["worktree"] = json!(folder);
                Ok(())
            }
            _ => Ok(()),
        }
    }

    pub fn bends(&self, state: &Value) -> Result<Vec<Bend>, String> {
        let (ticket, phase) = (&self.asked.ticket, self.asked.phase);
        if state["phase"] == "grill" && phase != "grill" && state["knowledge"].is_null() {
            return Err(format!("can't leave the grill before the knowledge check: run `stage.py knowledge {ticket} <paths the work touches>`"));
        }
        let mut bends = Vec::new();
        if place_of(phase) >= place_of("deploy") {
            bends.extend(self.diagram()?);
        }
        if phase == "retro" && state["phase"] != "retro" {
            bends.extend(self.pull_request()?);
            bends.extend(self.signed_off()?);
        }
        Ok(bends)
    }

    fn diagram(&self) -> Result<Option<Bend>, String> {
        let (ticket, phase) = (&self.asked.ticket, self.asked.phase);
        let Some(problem) = diagram::problem(self.runs, ticket, None).unwrap_or_else(Some) else {
            return Ok(None);
        };
        let what = format!("advance {ticket} {phase}: {problem}");
        bent(self.asked, SKIP_DIAGRAM, "skip-diagram", what).map(Some).ok_or_else(|| {
            format!("can't advance to {phase}: {problem}\nIf the check itself can't run here, rerun with --skip-diagram \"<reason>\" (logged).")
        })
    }

    fn pull_request(&self) -> Result<Option<Bend>, String> {
        let ticket = &self.asked.ticket;
        let found = python(self.cwd, "implement", "scripts/for_jig.py", &["pr", ticket]);
        let found = found.unwrap_or_else(|why| why);
        if ["OPEN", "MERGED"].contains(&found.as_str()) {
            return Ok(None);
        }
        let found = if found.is_empty() {
            "none found"
        } else {
            &found
        };
        let what = format!("advance {ticket} retro");
        bent(self.asked, NO_PR, "retro-needs-pr", what).map(Some).ok_or_else(|| {
            format!("the retro runs after sign-off, and this branch has no open pull request ({found}). Open the PR first (`gate outward`), or, when the run has no PR (the developer said so), rerun with --no-pr \"<reason>\" (logged).")
        })
    }

    fn signed_off(&self) -> Result<Option<Bend>, String> {
        let ticket = &self.asked.ticket;
        let command = self.settings.values["signedOff"].as_str();
        let Some(command) = command.filter(|command| !command.trim().is_empty()) else {
            return Ok(None);
        };
        let output = Command::new("sh")
            .arg("-c")
            .arg(format!("{command} {}", quote(ticket)))
            .env_remove(SKILLS_BESIDE_THE_CALLER)
            .current_dir(self.cwd)
            .output()
            .map_err(|e| format!("can't run the project's signedOff check: {e}"))?;
        if output.status.success() {
            return Ok(None);
        }
        let said = [&output.stderr, &output.stdout].map(|said| String::from_utf8_lossy(said));
        let said = said
            .iter()
            .map(|said| said.trim())
            .find(|said| !said.is_empty());
        let code = output.status.code().unwrap_or(-1);
        let problem = said.map_or(format!("exit {code}"), str::to_string);
        let what = format!("advance {ticket} retro: {problem}");
        bent(self.asked, NOT_SIGNED_OFF, "retro-needs-sign-off", what).map(Some).ok_or_else(|| {
            format!("the retro runs after sign-off, and the project's signedOff check says no:\n{problem}\nFinish the ticket's outward steps first, or, when the developer said sign-off comes later, rerun with --not-signed-off \"<reason>\" (logged).")
        })
    }
}
