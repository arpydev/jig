use super::diagram;
use crate::repo::helper;
use crate::runs::Locked;
use serde_json::{json, Value};
use std::path::Path;
use std::process::Command;

const BY_DEVELOPER: &str = "developer";
const BY_LEVEL: &str = "autonomy level";

pub enum Answer {
    Yes(&'static str),
    Ask(String),
}

pub struct Approval<'a> {
    pub main: &'a Path,
    pub runs: &'a Path,
    pub run: &'a str,
    pub id: &'a str,
    pub replanned: bool,
}

impl Approval<'_> {
    pub fn answer(&self, held: &mut Locked, tip: &str, approved: bool) -> Result<Answer, String> {
        let saved = held.state["tickets"][self.id]["approval"].clone();
        let another_commit = saved["commit"].is_string() && saved["commit"] != tip;
        if !another_commit && (approved || saved["given"] == true) {
            self.save(held, tip, true)?;
            return Ok(Answer::Yes(BY_DEVELOPER));
        }
        let ticket = &held.state["tickets"][self.id];
        let unreported = ticket["status"] != "conflict"
            && ticket
                .get("reportedCommit")
                .is_some_and(|commit| commit != tip);
        if !unreported && self.gate()? {
            return Ok(Answer::Yes(BY_LEVEL));
        }
        self.save(held, tip, false)?;
        let ticket = &held.state["tickets"][self.id];
        let question = self.question(ticket)?;
        let branch = ticket["branch"].as_str().unwrap_or("the branch");
        Ok(Answer::Ask(if another_commit {
            format!("{branch} has changed since the developer was asked about it, so their answer doesn't cover it.\n{question}")
        } else if unreported {
            format!("{branch} has changed since its report, so the report doesn't cover it.\n{question}")
        } else {
            question
        }))
    }

    fn save(&self, held: &mut Locked, tip: &str, given: bool) -> Result<(), String> {
        held.state["tickets"][self.id]["approval"] = json!({"commit": tip, "given": given});
        held.save_with_agents()
    }

    fn gate(&self) -> Result<bool, String> {
        let what = format!("merge {}", self.id);
        self.driver(&["gate", self.run, "merge", "--what", &what])
            .map(|answer| answer == "go")
    }

    pub fn log(&self, what: &str, why: &str) -> Result<(), String> {
        self.driver(&["decide", self.run, what, "--why", why])
            .map(drop)
    }

    fn driver(&self, args: &[&str]) -> Result<String, String> {
        self.python("implement-spec", "scripts/drive.py", args)
    }

    fn python(&self, skill: &str, script: &str, args: &[&str]) -> Result<String, String> {
        let output = Command::new("python3")
            .arg(helper(skill, script))
            .args(args)
            .arg("--repo")
            .arg(self.main)
            .output()
            .map_err(|e| format!("can't run python3: {e}"))?;
        if output.status.success() {
            return Ok(String::from_utf8_lossy(&output.stdout).trim().to_string());
        }
        let why = String::from_utf8_lossy(&output.stderr);
        Err(format!("{script} couldn't answer: {}", why.trim()))
    }

    fn question(&self, ticket: &Value) -> Result<String, String> {
        let level = self.python("grade-run", "scripts/ledger.py", &["level"])?;
        let text = |key: &str| ticket[key].as_str().unwrap_or_default();
        let proof = diagram::to_show(self.runs, self.run, self.id)
            .map_or_default(|page| format!("its proof diagram ({}) ", page.display()));
        let flag = if self.replanned { " --replanned" } else { "" };
        let (run, id) = (self.run, self.id);
        Ok(format!(
            "autonomy level {level}: show the developer ticket {id}, its report ({}), {proof}and `git diff --stat {:.7}...{}`, then run `drive.py merge {run} {id} --approved{flag}` on their yes",
            text("report"),
            text("baseCommit"),
            text("branch")
        ))
    }
}
