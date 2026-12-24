use super::implement::stops_here;
use super::run::Run;
use crate::cli::Outcome;
use crate::launch::{Hosts, InRun};
use crate::repo::helper;
use crate::runs::{self, Kind};
use crate::transition::HostRules;
use serde_json::Value;
use std::path::Path;
use std::process::{Command, Stdio};

pub const ARGS: &str = "[--host <host>] <run>";
pub const ABOUT: &str =
    "Grades a run and looks back on it, once its work is done and its transcripts are found.";

fn out_of_turn(run: &str, kind: Kind, state: &Value) -> Option<String> {
    let pending = |step: &str| state["steps"][step]["state"] == "pending";
    let first = format!("`jig resume {run}` carries it on");
    match kind {
        Kind::Spec if !pending("retro") => Some(format!("the retro of run {run} is already done")),
        Kind::Spec if pending("grade") => Some(format!(
            "run {run} is not graded yet, and its retro comes after that: {first}"
        )),
        Kind::Ticket if state["finished"].is_string() => Some(format!("run {run} is finished")),
        Kind::Ticket if state["phase"] != "retro" => Some(format!(
            "run {run} is at the {} phase, and its retro comes last: {first}",
            state["phase"].as_str().unwrap_or_default()
        )),
        _ => None,
    }
}

pub fn check_transcripts(main: &Path, run: &str) -> Result<(), String> {
    let output = Command::new("python3")
        .arg("-I")
        .arg(helper("grade-run", "scripts/transcript.py"))
        .args(["--run", run])
        .current_dir(main)
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .output()
        .map_err(|e| format!("can't run python3: {e}"))?;
    if output.status.success() {
        return Ok(());
    }
    let why = String::from_utf8_lossy(&output.stderr);
    Err(format!(
        "run {run} can't be graded, so its retro was not started. {}",
        why.trim()
    ))
}

pub fn run(roster: &'static Hosts, rules: &HostRules, cwd: &Path, args: &[String]) -> Outcome {
    let run = Run::named_in(roster, cwd, args)?;
    let settings = &run.workflow.settings;
    let (kind, state) = runs::find(&settings.runs()?, run.name)?;
    if let Some(problem) = out_of_turn(run.name, kind, &state) {
        return Err(problem.into());
    }
    let mut named = run.workflow.named;
    if kind == Kind::Ticket {
        let here = run.workflow.launcher.session_here(named)?;
        stops_here(&run, rules, &state, here.map(|(host, _)| host.name()))?;
        named = Some(rules.usual);
    }
    let request = format!("Do the retro of run {} in this conversation.", run.name);
    let follow = run.workflow.follow(&request, "retro", &["retro"])?;
    settings.has_worker()?;
    let join = match kind {
        Kind::Spec => run.join_spec(),
        Kind::Ticket => {
            check_transcripts(&settings.main, run.name)?;
            run.join_ticket()
        }
    };
    let text = format!("{follow}First run {join}, so this session joins the run.");
    run.open(&InRun {
        named,
        ..run.opening(&run.ask("retro", &text))
    })
}
