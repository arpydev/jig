use super::copy::figures;
use super::print::print;
use crate::cli::{Failure, Outcome};
use crate::launch::Hosts;
use crate::repo::Settings;
use std::path::Path;

pub const ARGS: &str = "<run> [--print [--session <session> [--after <event>] [--follow]]]";
pub const ABOUT: &str = "Copies what each session of a run did into the run's event files, then shows each session's figures. --print shows the events instead, one JSON line each; --after starts past an event, and --follow waits for more.";

pub fn command(roster: &Hosts, cwd: &Path, args: &[String]) -> Outcome {
    let [run, rest @ ..] = args else {
        return Err(Failure::Usage);
    };
    let runs = Settings::load(cwd)?.runs()?;
    match rest {
        [] => figures(roster, &runs, run),
        [flag, rest @ ..] if flag == "--print" => print(roster, &runs, run, rest),
        _ => Err(Failure::Usage),
    }
}
