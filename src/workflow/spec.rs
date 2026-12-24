use super::{Workflow, YES_FIRST};
use crate::cli::{Failure, Outcome};
use crate::grill;
use crate::launch::{another_command, parse, Hosts, Launch, Session};
use std::path::Path;
use std::time::SystemTime;

pub const ARGS: &str = "[--host <host>] [<launch>]";
pub const ABOUT: &str =
    "Writes the spec from a grill: reopens the project's latest one, or the one named, or uses the running session.";

const ROLE: &str = "spec";
const HOLDS_A_GRILL: [&str; 2] = [grill::ROLE, ROLE];
const SHOWN: usize = 80;

fn ago(then: SystemTime) -> String {
    let minutes = then.elapsed().unwrap_or_default().as_secs() / 60;
    match minutes {
        0..60 => format!("{minutes} min ago"),
        60..2880 => format!("{} h ago", minutes / 60),
        _ => format!("{} days ago", minutes / 1440),
    }
}

fn shown(launch: &Launch) -> String {
    let about = grill::idea(&launch.ask.text).map_or_else(
        || "a spec begun in a session".to_string(),
        |idea| {
            let first = idea.trim_start().lines().next().unwrap_or_default();
            first.chars().take(SHOWN).collect()
        },
    );
    let (id, host) = (&launch.id, &launch.host);
    format!("{id} on {host}, {}: {about}", ago(launch.started))
}

fn load(workflow: &Workflow, id: &str) -> Result<Launch, String> {
    let launch = workflow.launcher.load(id)?;
    if !HOLDS_A_GRILL.contains(&launch.ask.role.as_str()) {
        return Err(another_command(&launch));
    }
    if workflow.named.is_some_and(|host| host != launch.host) {
        return Err(format!("grill {id} is on {}", launch.host));
    }
    Ok(launch)
}

fn check_here(
    workflow: &Workflow,
    here: &Session,
    named: bool,
    grill: Option<&Launch>,
) -> Result<(), String> {
    let mut note = "Writing the spec from this conversation.".to_string();
    if let Some(other) = grill.filter(|grill| !workflow.launcher.holds(grill, here)) {
        let reopen = format!("`jig spec {}` in a terminal reopens it", other.id);
        if named {
            return Err(format!("that grill is another conversation: {reopen}"));
        }
        let about = shown(other);
        note = format!("{note} The latest saved grill is another one ({about}): {reopen}.");
    }
    eprintln!("{note}");
    Ok(())
}

pub fn run(roster: &'static Hosts, cwd: &Path, args: &[String]) -> Outcome {
    let (options, words) = parse(args, &["host"]).ok_or(Failure::Usage)?;
    let id = match words[..] {
        [] => None,
        [id] => Some(id),
        _ => return Err(Failure::Usage),
    };
    let workflow = Workflow::load(roster, cwd, options.get("host").copied())?;
    let request = "Turn what we agreed in this conversation into a spec.";
    let text = workflow.follow(request, "to-spec", &["spec"])?
        + "If this conversation already drafted or published the spec, carry on from there: never publish it twice.\n"
        + YES_FIRST;
    let mut ask = workflow.ask(ROLE, text);
    let launcher = &workflow.launcher;
    let grill = match id {
        Some(id) => Some(load(&workflow, id)?),
        None => launcher.latest(&HOLDS_A_GRILL, workflow.named)?,
    };
    if let Some(here) = launcher.session_here(workflow.named)? {
        check_here(&workflow, &here, id.is_some(), grill.as_ref())?;
        return launcher.join(here.0, here.1, &ask);
    }
    let grill = grill.ok_or_else(|| {
        "this project has no saved grill to write up: start one with `jig grill \"<idea>\"`"
            .to_string()
    })?;
    eprintln!("Writing the spec from grill {}", shown(&grill));
    ask.worktree.clone_from(&grill.ask.worktree);
    launcher.carry_on(&grill.id, &ask)
}
