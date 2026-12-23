use crate::cli::{Command, Outcome};
use crate::policy;
use std::path::Path;
pub const PRE_TOOL_COMMAND: Command = Command {
    name: "bench-pre-tool",
    args: "",
    about: "Prints what stage-guard.py prints for the event on stdin, for bench.py.",
    run: pre_tool,
};

fn pre_tool(cwd: &Path, _args: &[String]) -> Outcome {
    let input = std::io::read_to_string(std::io::stdin()).map_err(|e| e.to_string())?;
    let event = serde_json::from_str(&input).map_err(|e| e.to_string())?;
    Ok(policy::decision(&event, cwd))
}
