use super::{diagram, MAX_FIXES};
use serde_json::{json, Value};
use std::path::Path;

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
    match diagram::problem(runs, run, id) {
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
    let fixes = ticket["fixes"].as_u64().unwrap_or(0);
    if fixes >= MAX_FIXES {
        ticket["status"] = json!("blocked");
        return format!("{id} is now BLOCKED.");
    }
    ticket["status"] = json!("issues");
    ticket["fixes"] = json!(fixes + 1);
    let worktree = ticket["worktree"].as_str().unwrap_or("its worktree");
    format!("Start a fix agent in {worktree}.")
}
