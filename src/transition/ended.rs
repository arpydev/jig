use crate::cli::{Command, Failure, Outcome};
use crate::policy::stage_over;
use crate::repo::Settings;
use crate::runs;
use serde_json::Value;
use std::path::Path;

pub const COMMAND: Command = Command {
    name: "ended",
    args: "<ticket>",
    about: "Lists the sessions whose stage of a ticket run is over, one a line.",
    run: command,
};

fn command(cwd: &Path, args: &[String]) -> Outcome {
    let [ticket] = args else {
        return Err(Failure::Usage);
    };
    let state = runs::ticket(&Settings::load(cwd)?.runs()?, ticket)?;
    let ended = state["ended_sessions"].as_array().into_iter().flatten();
    let over = ended
        .filter_map(Value::as_str)
        .filter(|session| stage_over(&state, session));
    let mut out = String::new();
    for session in over {
        out.push_str(session);
        out.push('\n');
    }
    Ok(out)
}
