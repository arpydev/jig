use super::checks::{Checked, Place};
use crate::claim::set_up;
use crate::repo::Settings;
use crate::runs;
use std::fs::File;
use std::path::{Path, PathBuf};

pub enum Proof {
    Passed(String),
    Failed { tail: String, log: PathBuf },
    NotRun { why: String, undone: String },
}

pub struct Proving<'a> {
    pub settings: &'a Settings,
    pub runs: &'a Path,
    pub run: &'a str,
    pub id: &'a str,
    pub place: &'a Place<'a>,
    pub turn: &'a File,
}

impl Proving<'_> {
    pub fn prove(&self) -> Proof {
        if let Err(why) = self.set_up() {
            let undone = format!("worktreeSetup runs in the integration worktree once bootstrap ticket {} merges, so the merge was undone. Fix the ticket or the setting, then merge again.", self.id);
            return Proof::NotRun { why, undone };
        }
        match self.place.check(self.turn) {
            Ok(Checked::Skipped(tree)) => Proof::Passed(format!(
                "checks skipped, tree {tree:.7} already passed them in this run"
            )),
            Ok(Checked::Ran { passed: true, .. }) => Proof::Passed("checks pass".to_string()),
            Ok(Checked::Ran { tail, log, .. }) => Proof::Failed { tail, log },
            Err(why) => Proof::NotRun {
                why,
                undone: "So the merge was undone. Fix that, then merge again.".to_string(),
            },
        }
    }

    fn set_up(&self) -> Result<(), String> {
        let state = runs::spec(self.runs, self.run)?;
        let command = self.settings.values["worktreeSetup"].as_str();
        match command.filter(|command| !command.is_empty()) {
            Some(command) if state["bootstrap"] == self.id => {
                set_up(command, &self.settings.main, &self.place.folder)
            }
            _ => Ok(()),
        }
    }
}
