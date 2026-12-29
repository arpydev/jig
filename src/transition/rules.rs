use super::diagram::{self, Branch};
use super::MAX_FIXES;
use serde_json::{json, Value};
use std::path::Path;

pub struct Moved {
    pub status: &'static str,
    pub fixes: u64,
    pub why: Option<String>,
}

impl Moved {
    pub fn save(self, ticket: &mut Value) {
        ticket["status"] = json!(self.status);
        ticket["fixes"] = json!(self.fixes);
        match self.why {
            Some(why) => ticket["blockedWhy"] = json!(why),
            None => drop(take(ticket, "blockedWhy")),
        }
    }
}

pub fn blocked(fixes: u64, why: &str) -> Moved {
    Moved {
        status: "blocked",
        fixes,
        why: Some(why.to_string()),
    }
}

pub fn after_issues(fixes: u64) -> Moved {
    if fixes >= MAX_FIXES {
        return blocked(fixes, &format!("still ISSUES after {MAX_FIXES} fixes"));
    }
    Moved {
        status: "issues",
        fixes: fixes + 1,
        why: None,
    }
}

pub fn allowed(
    runs: &Path,
    run: &str,
    id: &str,
    state: &Value,
    replanned: bool,
) -> Result<(), String> {
    let ticket = &state["tickets"][id];
    let status = ticket["status"].as_str().unwrap_or_default();
    let on_new_plan = replanned && status == "issues";
    if on_new_plan && ticket["replannedAfter"] != ticket["report"] {
        return Err(format!("ticket {id} has no plan diagram re-recorded since its report, so --replanned doesn't apply: start a fix agent"));
    }
    if !on_new_plan && !["pass", "conflict"].contains(&status) {
        let or = if status == "issues" {
            " (or an ISSUES ticket on a re-recorded plan diagram, with --replanned)"
        } else {
            ""
        };
        return Err(format!(
            "ticket {id} is {status}; only a PASS ticket merges{or}"
        ));
    }
    let branch = Branch {
        folder: Path::new(ticket["worktree"].as_str().unwrap_or_default()),
        rev: "HEAD",
    };
    match diagram::problem(runs, run, Some(id), &branch) {
        Ok(None) => Ok(()),
        Ok(Some(problem)) => Err(format!(
            "{id} can't merge, at any autonomy level: {problem}"
        )),
        Err(why) => Err(format!("{id} can't merge: {why}")),
    }
}

pub fn message(state: &Value, id: &str) -> String {
    let title = state["tickets"][id]["title"].as_str();
    let number = id.bytes().all(|b| b.is_ascii_digit());
    let hash = if number { "#" } else { "" };
    format!("{} ({hash}{})", title.unwrap_or_default(), id)
}

pub fn take(ticket: &mut Value, key: &str) -> Option<Value> {
    ticket.as_object_mut()?.shift_remove(key)
}

pub fn forget(state: &mut Value, id: &str) {
    take(&mut state["tickets"][id], "merging");
}

pub fn send_back(state: &mut Value, id: &str) -> String {
    forget(state, id);
    let ticket = &mut state["tickets"][id];
    take(ticket, "replannedAfter");
    after_issues(ticket["fixes"].as_u64().unwrap_or(0)).save(ticket);
    if ticket["status"] == "blocked" {
        return format!("{id} is now BLOCKED.");
    }
    let worktree = ticket["worktree"].as_str().unwrap_or("its worktree");
    format!("Start a fix agent in {worktree}.")
}
