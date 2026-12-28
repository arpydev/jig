use super::{diagram, git, python};
use crate::runs::Locked;
use serde_json::{json, Value};
use std::path::Path;

const BY_DEVELOPER: &str = "developer";
const BY_LEVEL: &str = "autonomy level";

pub enum Answer {
    Yes(&'static str),
    Ask(String),
}

enum Standing {
    Given,
    Level,
    Unreported,
}

fn another_commit(ticket: &Value, tip: &str) -> bool {
    let commit = &ticket["approval"]["commit"];
    commit.is_string() && commit != tip
}

fn standing(ticket: &Value, tip: &str, approved: bool) -> Standing {
    if !another_commit(ticket, tip) && (approved || ticket["approval"]["given"] == true) {
        return Standing::Given;
    }
    let reported = ticket.get("reportedCommit");
    if ticket["status"] != "conflict" && reported.is_some_and(|commit| commit != tip) {
        return Standing::Unreported;
    }
    Standing::Level
}

pub fn waits_for_yes(main: &Path, ticket: &Value, level_waits: bool) -> bool {
    let branch = ticket["branch"].as_str().unwrap_or_default();
    let name = format!("refs/heads/{branch}^{{commit}}");
    let tip = git(main, &["rev-parse", "--verify", "--quiet", &name]).unwrap_or_default();
    match standing(ticket, &tip, false) {
        Standing::Given => false,
        Standing::Level => level_waits,
        Standing::Unreported => true,
    }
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
        let ticket = &held.state["tickets"][self.id];
        let another_commit = another_commit(ticket, tip);
        let standing = standing(ticket, tip, approved);
        if matches!(standing, Standing::Given) {
            self.save(held, tip, true)?;
            return Ok(Answer::Yes(BY_DEVELOPER));
        }
        let unreported = matches!(standing, Standing::Unreported);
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
        python(self.main, "implement-spec", "scripts/drive.py", args)
    }

    fn question(&self, ticket: &Value) -> Result<String, String> {
        let level = python(self.main, "grade-run", "scripts/ledger.py", &["level"])?;
        let text = |key: &str| ticket[key].as_str().unwrap_or_default();
        let proof = diagram::to_show(self.runs, self.run, self.id)
            .map_or_default(|page| format!("its proof diagram ({}) ", page.display()));
        let flag = if self.replanned { " --replanned" } else { "" };
        let (run, id) = (self.run, self.id);
        Ok(format!(
            "autonomy level {level}: show the developer ticket {id}, its report ({}), {proof}and `git diff --stat {:.7}...{}`, then run `~/.jig/bin/jig merge {run} {id} --approved{flag}` on their yes",
            text("report"),
            text("baseCommit"),
            text("branch")
        ))
    }
}
