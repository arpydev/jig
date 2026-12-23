mod approval;
mod checks;
mod diagram;
mod integration;
mod merge;
mod proof;
mod report;
mod rules;

pub use checks::COMMAND as CHECKS;
pub use merge::COMMAND as MERGE;
pub use report::COMMAND as REPORT;

use crate::runs::in_run_name;
use serde_json::Value;

const MAX_FIXES: u64 = 2;

fn ticket<'a>(state: &'a Value, run: &str, id: &str) -> Result<&'a Value, String> {
    state["tickets"]
        .get(id)
        .ok_or_else(|| format!("no ticket {id} in run {run}"))
}

fn in_file_name(id: &str) -> String {
    id.replace(|c| !in_run_name(c), "-")
}
