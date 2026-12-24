use super::Step;
use crate::cli::Failure;
use crate::runs::{place_of, Locked, PHASES};
use crate::status::checkpoint_after;
use crate::transition::{git, python};
use serde_json::{json, Value};
use std::path::Path;

pub const WAITS: u8 = 3;
const MAY_PASS_AT_A_LEVEL: &str = "layer";

pub struct Passed {
    pub note: String,
    pub retried: bool,
}

fn passes(from: &str, to: &str) -> Vec<&'static str> {
    let between = PHASES.iter().take(place_of(to)).skip(place_of(from));
    let mut names: Vec<&str> = between
        .filter_map(|phase| checkpoint_after(phase))
        .collect();
    names.sort_by_key(|name| *name == MAY_PASS_AT_A_LEVEL);
    names.dedup();
    names
}

impl Step<'_> {
    pub fn checkpoint(&self, held: &mut Locked) -> Result<Passed, Failure> {
        let phase = self.asked.phase;
        let from = held.state["phase"].as_str().unwrap_or_default().to_string();
        let names = passes(&from, phase);
        let mut passed = Passed {
            note: String::new(),
            retried: false,
        };
        if names.is_empty() {
            return Ok(passed);
        }
        let commit = self.commit(&held.state);
        let saved = &held.state["checkpoint"];
        let moved = saved["phase"] == phase
            && saved["commit"].is_string()
            && saved["commit"] != json!(commit);
        let with = self.asked.flags();
        let entry = |mut entry: Value| {
            if !with.is_empty() {
                entry["with"] = json!(with);
            }
            entry
        };
        let yes = entry(json!({"phase": phase, "status": "approved", "commit": commit}));
        passed.retried = held.state["checkpoint"] == yes;
        if self.asked.approved && !moved || passed.retried {
            Self::keep(held, yes)?;
            return Ok(passed);
        }
        for name in names {
            if !self.gate(name, &from)? {
                let mut waiting = entry(json!({"phase": phase, "status": "waiting"}));
                if let Some(commit) = commit {
                    waiting["commit"] = json!(commit);
                }
                Self::keep(held, waiting)?;
                return Err(Failure::Stopped(WAITS, self.question(name, &from, moved)?));
            }
            passed.note = format!(
                "{}{}: passed the {name} checkpoint without asking; the autonomy level allows it.\n",
                passed.note,
                self.asked.ticket
            );
        }
        Ok(passed)
    }

    fn commit(&self, state: &Value) -> Option<String> {
        let at = |folder: &Path, what: &str| {
            git(folder, &["rev-parse", "--verify", "--quiet", what]).ok()
        };
        let owner = &state["owner"];
        match (owner["worktree"].as_str(), owner["branch"].as_str()) {
            (Some(worktree), Some(branch)) if !Path::new(worktree).is_dir() => {
                let as_asked = || state["checkpoint"]["commit"].as_str().map(str::to_string);
                at(self.cwd, &format!("refs/heads/{branch}")).or_else(as_asked)
            }
            (Some(worktree), _) => at(Path::new(worktree), "HEAD"),
            _ => at(self.cwd, "HEAD"),
        }
    }

    fn keep(held: &mut Locked, checkpoint: Value) -> Result<(), String> {
        held.state["checkpoint"] = checkpoint;
        held.save()
    }

    fn gate(&self, name: &str, from: &str) -> Result<bool, String> {
        let (ticket, to) = (&self.asked.ticket, self.asked.phase);
        let what = format!("{ticket} moves from {from} to {to}");
        let asked = ["gate", ticket, name, &what];
        python(
            &self.settings.main,
            "implement",
            "scripts/for_jig.py",
            &asked,
        )
        .map(|answer| answer == "go")
    }

    fn question(&self, name: &str, from: &str, moved: bool) -> Result<String, String> {
        let level = python(
            &self.settings.main,
            "grade-run",
            "scripts/ledger.py",
            &["level"],
        )?;
        let ticket = &self.asked.ticket;
        let why = if moved {
            format!("{ticket}: the work has changed since the developer was asked, so their yes doesn't cover its last commit.\n")
        } else {
            String::new()
        };
        Ok(format!(
            "{why}{ticket}: the {name} checkpoint waits for the developer (autonomy level {level}). Show them what the {from} phase did; on their yes, run this command again with --approved."
        ))
    }
}
