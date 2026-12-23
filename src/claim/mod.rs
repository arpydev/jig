mod worktree;

use crate::cli::{Command, Failure, Outcome};
use crate::repo::Settings;
use crate::runs::{in_run_name, Locked};
use crate::schedule;
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
pub use worktree::set_up;
use worktree::{Found, Git, Target};

pub const COMMAND: Command = Command {
    name: "claim",
    args: "<run> <ticket>",
    about: "Starts a ticket of a spec run in its own branch and worktree, or finishes a claim that was interrupted.",
    run,
};

fn run(cwd: &Path, args: &[String]) -> Outcome {
    let [run, ticket] = args else {
        return Err(Failure::Usage);
    };
    Ok(claim(&Settings::load(cwd)?, run, ticket)?)
}

fn claim(settings: &Settings, run: &str, id: &str) -> Result<String, String> {
    let mut held = Locked::open(&settings.runs()?, run)?;
    held.join()?;
    let ticket = held.state["tickets"]
        .get(id)
        .ok_or_else(|| format!("no ticket {id} in run {run}"))?;
    let recorded = ticket.get("claim").cloned();
    if let Some(why) = schedule::refusal(&held.state, id, settings.implementers()) {
        return Err(why);
    }
    let fresh = fresh_target(settings, &held, run, id)?;
    let (target, note) = match recorded {
        None => (start(settings, &mut held, id, fresh)?, String::new()),
        Some(record) => resume(settings, &mut held, id, fresh, &record)?,
    };
    if let Some(command) = setup_command(settings, &held.state, id) {
        set_up(command, &settings.main, &target.path)?;
    }
    finish(&mut held, id, &target)?;
    Ok(format!(
        "{note}{id}: worktree {} on {} at {:.7}. Start its implementer there, then `drive.py started {run} {id} --agent <id>`\n",
        target.path.display(),
        target.branch,
        target.commit
    ))
}

fn git<'a>(settings: &'a Settings, held: &'a Locked) -> Git<'a> {
    Git {
        main: &settings.main,
        lock_held_until_git_exits: &held.lock,
    }
}

fn integration(state: &Value) -> Result<&str, String> {
    state["branch"]
        .as_str()
        .ok_or_else(|| "the run has no integration branch".to_string())
}

fn fresh_target(settings: &Settings, held: &Locked, run: &str, id: &str) -> Result<Target, String> {
    let branch = integration(&held.state)?;
    let name = id.replace(|c| !in_run_name(c), "-");
    let worktrees = settings.worktrees();
    let tip = git(settings, held).tip(branch)?;
    Ok(Target {
        branch: format!("{branch}-{name}"),
        path: worktrees.join(format!("{run}-{name}")),
        commit: last_checked(&held.state).unwrap_or(tip),
    })
}

fn last_checked(state: &Value) -> Option<String> {
    let tickets = state["tickets"].as_object()?;
    let before_a_merge = |ticket: &Value| ticket["merging"]["onto"].as_str().map(str::to_string);
    tickets.values().find_map(before_a_merge)
}

fn start(
    settings: &Settings,
    held: &mut Locked,
    id: &str,
    target: Target,
) -> Result<Target, String> {
    let found = match git(settings, held).find(&target)? {
        Found::Nothing => return create(settings, held, id, target),
        Found::Branch => format!("branch {} already exists", target.branch),
        Found::Worktree => format!("a worktree already exists at {}", target.path.display()),
        Found::Other(found) => found,
    };
    Err(stopped(
        id,
        &format!("{found}, and no claim of this run recorded making it"),
    ))
}

fn resume(
    settings: &Settings,
    held: &mut Locked,
    id: &str,
    fresh: Target,
    record: &Value,
) -> Result<(Target, String), String> {
    let target = read_record(record)
        .ok_or_else(|| stopped(id, "its claim record in the run's state is damaged"))?;
    let git = git(settings, held);
    let left = match git.find(&target)? {
        Found::Nothing => {
            return Ok((create(settings, held, id, fresh)?, String::new()));
        }
        Found::Branch => {
            git.add(&target, false)?;
            "branch"
        }
        Found::Worktree => "worktree",
        Found::Other(found) => return Err(stopped(id, &found)),
    };
    let moved = if target.commit == fresh.commit {
        String::new()
    } else {
        let branch = integration(&held.state)?;
        format!(
            "; {branch} has moved on since, so merge it into {} first",
            target.branch
        )
    };
    let note = format!("{id}: reused the {left} an interrupted claim left{moved}\n");
    Ok((target, note))
}

fn stopped(id: &str, found: &str) -> String {
    format!("ticket {id} can't be claimed: {found}\nNothing was changed. If it isn't needed, remove it and claim again.")
}

fn read_record(record: &Value) -> Option<Target> {
    let field = |key: &str| record[key].as_str().map(ToString::to_string);
    Some(Target {
        branch: field("branch")?,
        path: PathBuf::from(field("worktree")?),
        commit: field("baseCommit")?,
    })
}

fn create(
    settings: &Settings,
    held: &mut Locked,
    id: &str,
    target: Target,
) -> Result<Target, String> {
    held.state["tickets"][id]["claim"] = json!({
        "branch": target.branch,
        "worktree": target.path.to_string_lossy(),
        "baseCommit": target.commit,
    });
    held.save()?;
    git(settings, held).add(&target, true)?;
    Ok(target)
}

fn setup_command<'a>(settings: &'a Settings, state: &Value, id: &str) -> Option<&'a str> {
    let awaited = state["bootstrap"].as_str() == Some(id);
    settings.values["worktreeSetup"]
        .as_str()
        .filter(|command| !awaited && !command.is_empty())
}

fn finish(held: &mut Locked, id: &str, target: &Target) -> Result<(), String> {
    let ticket = &mut held.state["tickets"][id];
    ticket["status"] = json!("running");
    ticket["branch"] = json!(target.branch);
    ticket["worktree"] = json!(target.path.to_string_lossy());
    ticket["baseCommit"] = json!(target.commit);
    if let Some(fields) = ticket.as_object_mut() {
        fields.shift_remove("claim");
    }
    held.save_with_agents()
}
