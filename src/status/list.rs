use super::{sessions, state, Status, SCHEMA_VERSION};
use crate::cli::{Command, Failure, Outcome};
use crate::events::Log;
use crate::gate::waiting_phase;
use crate::repo::Settings;
use crate::runs::{self, Kind, Listed};
use crate::schedule::{next_step, tickets};
use serde_json::{json, Value};
use std::path::Path;

pub const COMMAND: Command = Command {
    name: "runs",
    args: "",
    about: state::ABOUT,
    run,
};

fn entry(project: &str, listed: &Listed) -> Value {
    json!({
        "project": project,
        "run": listed.name,
        "kind": match listed.kind { Kind::Spec => "spec", Kind::Ticket => "ticket" },
        "title": null,
        "state": state::UNKNOWN,
        "phase": null,
        "progress": null,
        "owner": null,
        "checkpoint": null,
        "sessions": null,
        "started": null,
        "finished": null,
        "problem": null,
    })
}

fn ticket(out: &mut Value, saved: &Value) {
    let waiting = waiting_phase(saved).ok().flatten();
    out["phase"] = saved["phase"].clone();
    out["owner"] = saved["owner"].clone();
    out["checkpoint"] = json!(waiting.map(|phase| json!({"phase": phase})));
}

fn spec(out: &mut Value, saved: &Value) {
    let all = tickets(saved);
    let merged = all.values().filter(|t| t["status"] == "merged").count();
    let next = next_step(saved, "explore");
    out["phase"] = json!(next);
    out["progress"] = json!({"merged": merged, "tickets": all.len()});
    out["owner"] = json!({"host": null, "branch": saved["branch"], "worktree": saved["worktree"]});
}

fn spec_wait(cwd: &Path, run: &str) -> Result<Value, String> {
    let status = Status::read(cwd, run, true)?.json();
    Ok(status["approvals"][0].clone())
}

pub fn run_state(
    cwd: &Path,
    run: &str,
    kind: Kind,
    saved: &Value,
) -> Result<(&'static str, Option<Value>), String> {
    let state = state::of(kind, saved, false);
    if !matches!(kind, Kind::Spec) || state == "finished" {
        return Ok((state, None));
    }
    let checkpoint = spec_wait(cwd, run)?;
    let state = state::of(kind, saved, !checkpoint.is_null());
    Ok((state, Some(checkpoint)))
}

fn fill(out: &mut Value, cwd: &Path, runs: &Path, listed: &Listed) -> Result<(), String> {
    let (_, saved) = runs::find(runs, &listed.name)?;
    match listed.kind {
        Kind::Spec => spec(out, &saved),
        Kind::Ticket => ticket(out, &saved),
    }
    out["title"] = saved["title"].clone();
    out["started"] = saved["startedAt"].clone();
    out["finished"] = json!(state::finished_at(&saved));
    let (state, checkpoint) = run_state(cwd, &listed.name, listed.kind, &saved)?;
    if let Some(checkpoint) = checkpoint {
        out["checkpoint"] = checkpoint;
    }
    out["state"] = json!(state);
    let log = Log::open(runs, &listed.name);
    out["sessions"] = sessions::counts(&log, listed.kind, &saved, state)?;
    Ok(())
}

fn shown(project: &str, cwd: &Path, runs: &Path, listed: &Listed) -> Value {
    let mut out = entry(project, listed);
    if let Err(problem) = fill(&mut out, cwd, runs, listed) {
        out["problem"] = json!(problem);
    }
    out
}

pub fn listing(cwd: &Path) -> Result<Value, String> {
    let settings = Settings::load(cwd)?;
    let folder = settings.runs()?;
    let project = settings.main.file_name().unwrap_or_default();
    let project = project.to_string_lossy();
    let all = runs::list(&folder)?;
    let listed: Vec<Value> = all
        .iter()
        .map(|l| shown(&project, cwd, &folder, l))
        .collect();
    Ok(json!({"schemaVersion": SCHEMA_VERSION, "runs": listed}))
}

fn run(cwd: &Path, args: &[String]) -> Outcome {
    if !args.is_empty() {
        return Err(Failure::Usage);
    }
    Ok(format!("{:#}\n", listing(cwd)?))
}
