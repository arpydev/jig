use super::state;
use crate::cli::{Command, Failure, Outcome};
use crate::gate::waiting_phase;
use crate::repo::Settings;
use crate::runs::{self, Kind, Listed};
use crate::schedule::{tickets, STEPS};
use serde_json::{json, Value};
use std::path::Path;

const SCHEMA_VERSION: u32 = 1;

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
    let next = STEPS.iter().find(|(step, _)| !state::settled(saved, step));
    out["phase"] = json!(next.map(|(step, _)| step));
    out["progress"] = json!({"merged": merged, "tickets": all.len()});
    out["owner"] = json!({"host": null, "branch": saved["branch"], "worktree": saved["worktree"]});
}

fn shown(project: &str, runs: &Path, listed: &Listed) -> Value {
    let mut out = entry(project, listed);
    let read = match listed.kind {
        Kind::Spec => runs::spec(runs, &listed.name),
        Kind::Ticket => runs::ticket(runs, &listed.name),
    };
    let saved = match read {
        Ok(saved) => saved,
        Err(problem) => {
            out["problem"] = json!(problem);
            return out;
        }
    };
    match listed.kind {
        Kind::Spec => spec(&mut out, &saved),
        Kind::Ticket => ticket(&mut out, &saved),
    }
    let finished = saved.get("finishedAt").unwrap_or(&saved["finished"]);
    out["state"] = json!(state::of(listed.kind, &saved));
    out["title"] = saved["title"].clone();
    out["started"] = saved["startedAt"].clone();
    out["finished"] = finished.clone();
    out
}

fn run(cwd: &Path, args: &[String]) -> Outcome {
    if !args.is_empty() {
        return Err(Failure::Usage);
    }
    let settings = Settings::load(cwd)?;
    let folder = settings.runs()?;
    let project = settings.main.file_name().unwrap_or_default();
    let project = project.to_string_lossy();
    let all = runs::list(&folder)?;
    let listed: Vec<Value> = all.iter().map(|l| shown(&project, &folder, l)).collect();
    let out = json!({"schemaVersion": SCHEMA_VERSION, "runs": listed});
    Ok(format!("{out:#}\n"))
}
