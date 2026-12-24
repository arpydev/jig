use super::{parse, Ask, Hosts, Launcher, Mode};
use crate::cli::{Failure, Outcome};
use crate::repo::{main_checkout, Settings};
use crate::runs;
use std::fs;
use std::path::{Path, PathBuf};

pub const ARGS: &str =
    "<run> --role <role> --brief <file> --worktree <path> [--host <host>] | --resume <launch>";
pub const ABOUT: &str =
    "Runs one brief in a fresh unattended session on a host, and prints its progress and result as Jig events.";

const UNATTENDED: &str = "Nobody can answer questions in this session. Work through the brief below in that role, then end with the whole result: your last message goes back to the session that started you.";

fn worktree(settings: &Settings, path: &str) -> Result<PathBuf, String> {
    let problem = || format!("{path} is not a worktree of {}", settings.main.display());
    let path = fs::canonicalize(path).map_err(|_| problem())?;
    if path.join(".git").exists() && main_checkout(&path).as_ref() == Some(&settings.main) {
        return Ok(path);
    }
    Err(problem())
}

fn brief(path: &str) -> Result<String, String> {
    let text = fs::read_to_string(path).map_err(|e| format!("can't read the brief {path}: {e}"))?;
    if text.trim().is_empty() {
        return Err(format!("the brief {path} is empty"));
    }
    Ok(format!("{UNATTENDED}\n\n{text}"))
}

pub fn run(roster: &'static Hosts, cwd: &Path, args: &[String]) -> Outcome {
    let known = ["role", "brief", "worktree", "host", "resume"];
    let (options, rest) = parse(args, &known).ok_or(Failure::Usage)?;
    let settings = Settings::load(cwd)?;
    let launcher = Launcher::new(roster, &settings)?;
    if let Some(launch) = options.get("resume") {
        if options.len() > 1 || !rest.is_empty() {
            return Err(Failure::Usage);
        }
        return launcher.resume(launch, Mode::Unattended, None);
    }
    let required = |name| options.get(name).copied().ok_or(Failure::Usage);
    let ([run], role) = (&rest[..], required("role")?.trim()) else {
        return Err(Failure::Usage);
    };
    let (path, folder) = (required("brief")?, required("worktree")?);
    if role.is_empty() {
        return Err(Failure::Usage);
    }
    runs::find(&settings.runs()?, run)?;
    let ask = Ask {
        mode: Mode::Unattended,
        role: role.to_string(),
        run: Some((*run).to_string()),
        worktree: worktree(&settings, folder)?,
        text: brief(path)?,
        model: None,
        phase: None,
        auto: false,
    };
    let host = options.get("host").copied();
    let usual = match host {
        Some(_) => None,
        None => launcher.current(None)?.map(|(host, _)| host.name()),
    };
    launcher.start(&ask, host, usual)
}
