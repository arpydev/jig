use crate::cli::{Command, Failure, Outcome};
use crate::{policy, repo::Settings, runs, schedule};
use std::path::Path;

pub const NEXT_COMMAND: Command = Command {
    name: "bench-next",
    args: "<spec>",
    about: "Prints what drive.py next prints, for bench.py.",
    run: next,
};

pub const PRE_TOOL_COMMAND: Command = Command {
    name: "bench-pre-tool",
    args: "",
    about: "Prints what stage-guard.py prints for the event on stdin, for bench.py.",
    run: pre_tool,
};

fn next(cwd: &Path, args: &[String]) -> Outcome {
    let [spec] = args else {
        return Err(Failure::Usage);
    };
    let settings = Settings::load(cwd)?;
    let state = runs::spec(&settings.runs()?, spec)?;
    Ok(schedule::next_output(spec, &state, settings.implementers()))
}

fn pre_tool(cwd: &Path, _args: &[String]) -> Outcome {
    let input = std::io::read_to_string(std::io::stdin()).map_err(|e| e.to_string())?;
    let event = serde_json::from_str(&input).map_err(|e| e.to_string())?;
    Ok(policy::decision(&event, cwd))
}
