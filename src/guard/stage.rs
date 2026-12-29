use super::{log, marker, project, Fault, Request, Verdict};
use crate::json;
use crate::policy::{self, Call, Denial};
use crate::repo::Settings;
use crate::transition::{git, Proved};
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};

fn saved(folder: &Path, suffix: &str) -> Vec<(String, Value)> {
    let entries = fs::read_dir(folder).into_iter().flatten().flatten();
    let mut found: Vec<(String, Value)> = entries
        .filter_map(|entry| {
            let file = entry.file_name().to_string_lossy().into_owned();
            let name = file
                .strip_suffix(suffix)
                .filter(|_| !file.starts_with('.'))?;
            let text = fs::read_to_string(entry.path()).unwrap_or_default();
            let Ok(value) = json::read(&text) else {
                let fault = Fault::new("NotJson", "read-state");
                log::note("stage-guard", &fault, &format!("{file}: "));
                return None;
            };
            Some((name.to_string(), value))
        })
        .collect();
    found.sort_by(|a, b| a.0.cmp(&b.0));
    found
}

fn joined_run_data(session: &str) -> Option<PathBuf> {
    let text = fs::read_to_string(marker::path(session)).ok()?;
    let marker = json::read(&text).ok()?;
    let run = Path::new(marker["run"].as_str()?);
    Some(run.parent()?.parent()?.to_path_buf())
}

fn launched_as(session: &str, run_data: Option<&Path>, fits: impl Fn(&Value) -> bool) -> bool {
    let joined = joined_run_data(session);
    let folders: [Option<&Path>; 2] = [run_data, joined.as_deref()];
    let mut launches = folders
        .into_iter()
        .flatten()
        .flat_map(|folder| saved(&folder.join("launches"), ".json"));
    let found = launches.any(|(_, launch)| {
        let named = launch["session"].as_str().filter(|id| !id.is_empty());
        policy::is_the_launch(fits(&launch), named, launch["id"].as_str(), session)
    });
    found
}

fn in_background(session: &str, run_data: Option<&Path>) -> bool {
    launched_as(session, run_data, |launch| launch["mode"] == "background")
}

fn opened_by_jig(session: &str, run_data: Option<&Path>, ticket: &str) -> bool {
    launched_as(session, run_data, |launch| {
        launch["run"] == ticket && launch["status"] == "launched"
    })
}

fn unproved(call: &Call, states: &[(String, Value)]) -> Option<Denial> {
    policy::opens_pr(call).into_iter().find_map(|opening| {
        let current = || git(&opening.folder, &["rev-parse", "--abbrev-ref", "HEAD"]).ok();
        let branch = opening.head.clone().or_else(current)?;
        let (ticket, state) = states.iter().find(|(_, state)| {
            state["owner"]["branch"] == branch.as_str() && state["finished"].is_null()
        })?;
        let proved = Proved {
            folder: &opening.folder,
            ticket,
            branch: Some(&branch),
        };
        let problem = proved.problem(&state["proof"]).unwrap_or_else(Some)?;
        Some(Denial {
            rule: None,
            reason: format!("can't open the pull request for {ticket}'s branch: {problem}"),
        })
    })
}

fn judge(call: &Call, session: &str, settings: Option<&Settings>) -> Result<Option<Denial>, Fault> {
    let run_data = settings
        .filter(|settings| {
            settings.values["runData"]
                .as_str()
                .is_some_and(|f| !f.is_empty())
        })
        .and_then(|settings| settings.run_data().ok());
    if let Some(denied) = policy::named_holder_denial(&call.command) {
        return Ok(Some(denied));
    }
    let joined = joined_run_data(session).map(|folder| folder.join("runs"));
    let freed = |runs: &Path, states: &[(String, Value)]| {
        let launched = |ticket: &str| opened_by_jig(session, run_data.as_deref(), ticket);
        policy::free_denial(call, session, runs, states, launched)
    };
    if let Some(runs) = joined {
        let states = saved(&runs, "-implement.json");
        let denied = policy::taken_denial(session, &states).or_else(|| freed(&runs, &states));
        if denied.is_some() {
            return Ok(denied);
        }
    }
    let push = policy::push_denial(&call.command);
    if push.is_some() && in_background(session, run_data.as_deref()) {
        return Ok(push);
    }
    let Some(runs) = run_data.as_ref().map(|folder| folder.join("runs")) else {
        return Ok(None);
    };
    let states = saved(&runs, "-implement.json");
    if states.iter().any(|(_, state)| !state.is_object()) {
        return Err(Fault::new("NotAnObject", "read-state"));
    }
    let denied = freed(&runs, &states).or_else(|| unproved(call, &states));
    Ok(denied.or_else(|| policy::stage_denial(call, session, &runs, &states)))
}

pub fn verdict(request: &Request) -> Result<Verdict, Fault> {
    let Some(session) = request.session() else {
        return Ok(Verdict::default());
    };
    let found = project(&request.folder)?;
    let call = (request.host.call)(&request.event, &request.folder)?;
    let denial = judge(&call, session, found.settings.as_ref())?;
    Ok(Verdict {
        warning: found.warning,
        ..Verdict::of(denial)
    })
}
