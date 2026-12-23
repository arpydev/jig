mod checks;
mod diagram;
mod report;

pub use checks::COMMAND as CHECKS;
pub use report::COMMAND as REPORT;

use crate::runs::in_run_name;
use serde_json::Value;

fn ticket<'a>(state: &'a Value, run: &str, id: &str) -> Result<&'a Value, String> {
    state["tickets"]
        .get(id)
        .ok_or_else(|| format!("no ticket {id} in run {run}"))
}

fn in_file_name(id: &str) -> String {
    id.replace(|c| !in_run_name(c), "-")
}
