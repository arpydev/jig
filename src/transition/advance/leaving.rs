use super::asked::{Move, NOT_SIGNED_OFF, NO_PR, SKIP_DIAGRAM};
use super::{Next, Step};
use crate::repo::{quote, SKILLS_BESIDE_THE_CALLER};
use crate::runs::{place_of, Locked};
use crate::transition::{diagram, git, published_pr, pull_request, triage, Branch, Proved};
use serde_json::{json, Value};
use std::fs;
use std::path::Path;
use std::process::Command;

pub struct Bend {
    pub rule: &'static str,
    pub reason: String,
    pub what: String,
}

fn linked_worktree(cwd: &Path, main: &Path) -> Option<(String, String)> {
    let top = fs::canonicalize(git(cwd, &["rev-parse", "--show-toplevel"]).ok()?).ok()?;
    if top == main {
        return None;
    }
    let branch = git(cwd, &["rev-parse", "--abbrev-ref", "HEAD"]).ok()?;
    Some((branch, top.to_string_lossy().into_owned()))
}

pub fn uncommitted(state: &Value) -> Result<(), String> {
    state["owner"]["worktree"]
        .as_str()
        .map_or(Ok(()), |worktree| clean(Path::new(worktree)))
}

pub fn clean(folder: &Path) -> Result<(), String> {
    match git(folder, &["status", "--porcelain"]) {
        Ok(changes) if !changes.is_empty() => Err(format!("{} has uncommitted changes, which the branch doesn't hold:\n{changes}\nCommit them, then rerun.", folder.display())),
        _ => Ok(()),
    }
}

pub fn in_its_worktree(
    state: &mut Value,
    cwd: &Path,
    main: &Path,
    in_retro: bool,
) -> Result<(), String> {
    if !state["owner"].is_object() {
        return Ok(());
    }
    let owner = &state["owner"];
    let branch = owner["branch"].as_str().unwrap_or_default();
    let builds_in = owner["worktree"].as_str();
    match (linked_worktree(cwd, main), builds_in) {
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

fn leaves_review(state: &Value, to: &str) -> bool {
    let review = place_of("review");
    let from = state["phase"].as_str().unwrap_or_default();
    place_of(from) <= review && place_of(to) > review
}

fn bent(asked: &Move, flag: &str, rule: &'static str, what: String) -> Option<Bend> {
    let reason = asked.reason(flag)?.to_string();
    Some(Bend { rule, reason, what })
}

impl Step<'_> {
    pub fn in_its_worktree(&self, state: &mut Value) -> Result<(), String> {
        let in_retro = state["phase"] == "retro" || self.asked.phase == "retro";
        in_its_worktree(state, self.cwd, &self.settings.main, in_retro)
    }

    fn proved<'a>(&'a self, state: &'a Value) -> Proved<'a> {
        Proved {
            folder: self.cwd,
            ticket: &self.asked.ticket,
            branch: state["owner"]["branch"].as_str(),
        }
    }

    fn check_proof(&self, state: &Value) -> Result<(), String> {
        let problem = self.proved(state).problem(&state["proof"])?;
        problem.map_or(Ok(()), |problem| {
            Err(format!("can't start the retro: {problem}"))
        })
    }

    fn prove(&self, state: &mut Value) -> Result<(), String> {
        uncommitted(state)?;
        if state["phase"] == "verify" && state["proof"].is_null() {
            state["proof"] = self.proved(state).record()?;
        }
        if state["proof"].is_null() {
            return Ok(());
        }
        self.check_proof(state)
    }

    pub fn leaving_keeping_proof(&self, held: &mut Locked) -> Result<Next, String> {
        let proof = held.state["proof"].clone();
        let next = self.leaving(&mut held.state);
        if next.is_err() && held.state["proof"] != proof {
            held.save()?;
        }
        next
    }

    pub fn unproved(&self, state: &Value) -> Result<(), String> {
        if self.asked.phase != "retro" || state["phase"] == "retro" || !state["proof"].is_null() {
            return Ok(());
        }
        self.check_proof(state)
    }

    pub fn bends(&self, state: &mut Value) -> Result<Vec<Bend>, String> {
        let (ticket, phase) = (&self.asked.ticket, self.asked.phase);
        if state["phase"] == "grill" && phase != "grill" && state["knowledge"].is_null() {
            return Err(format!("can't leave the grill before the knowledge check: run `stage.py knowledge {ticket} <paths the work touches>`"));
        }
        if state["phase"] == "grill"
            && phase != "grill"
            && state["startedAt"].is_string()
            && state["taskKind"].is_null()
        {
            return Err(format!("can't leave the grill without the kind of task: run `stage.py about {ticket} <kind> '<title>'`, with the kind the developer confirmed"));
        }
        let mut bends = Vec::new();
        if place_of(phase) >= place_of("review") {
            bends.extend(self.diagram(state)?);
        }
        if phase == "retro" && state["phase"] != "retro" {
            self.prove(state)?;
            let branch = state["owner"]["branch"].as_str();
            let no_pr = self.pull_request(branch)?;
            bends.extend(self.signed_off()?);
            let lines = triage::require(self.runs, ticket, state)?;
            if let Some(lines) = lines.filter(|_| no_pr.is_none()) {
                self.check_pr_description(branch, &lines)?;
            }
            bends.extend(no_pr);
        } else if leaves_review(state, phase) {
            triage::require(self.runs, ticket, state)?;
        }
        Ok(bends)
    }

    fn diagram(&self, state: &Value) -> Result<Option<Bend>, String> {
        let (ticket, phase) = (&self.asked.ticket, self.asked.phase);
        let branch = Branch {
            folder: self.cwd,
            rev: state["owner"]["branch"].as_str().unwrap_or("HEAD"),
        };
        let found = diagram::problem(self.runs, ticket, None, &branch);
        let Some(problem) = found.unwrap_or_else(Some) else {
            return Ok(None);
        };
        let what = format!("advance {ticket} {phase}: {problem}");
        bent(self.asked, SKIP_DIAGRAM, "skip-diagram", what).map(Some).ok_or_else(|| {
            format!("can't advance to {phase}: {problem}\nIf the check itself can't run here, rerun with --skip-diagram \"<reason>\" (logged).")
        })
    }

    fn pull_request(&self, branch: Option<&str>) -> Result<Option<Bend>, String> {
        let ticket = &self.asked.ticket;
        let found = match pull_request(self.cwd, ticket, branch) {
            Ok(Some(found)) if found.is(&["OPEN", "MERGED"]) => return Ok(None),
            Ok(Some(found)) => found.state,
            Ok(None) => "none found".to_string(),
            Err(why) => why,
        };
        let what = format!("advance {ticket} retro");
        bent(self.asked, NO_PR, "retro-needs-pr", what).map(Some).ok_or_else(|| {
            format!("the retro runs after sign-off, and this branch has no open pull request ({found}). Open the PR first (`gate outward`), or, when the run has no PR (the developer said so), rerun with --no-pr \"<reason>\" (logged).")
        })
    }

    fn check_pr_description(&self, branch: Option<&str>, lines: &[String]) -> Result<(), String> {
        let pr = published_pr(self.cwd, &self.asked.ticket, branch)?
            .filter(|pr| matches!(pr.state.as_str(), "OPEN" | "MERGED"))
            .ok_or("couldn't confirm the pull request description")?;
        if triage::body_contains(&pr.body, lines) {
            return Ok(());
        }
        let number = pr.number;
        Err(format!("PR #{number} has an out-of-date findings section. With the developer's approval, update its description from the triaged body before starting the retro."))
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
