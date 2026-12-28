use super::log::{Figures, Log};
use crate::cli::Outcome;
use crate::launch::{Host, Hosts};
use crate::runs;
use serde_json::Value;
use std::fmt::Write as _;
use std::path::Path;

fn host_of<'a>(roster: &'a Hosts, state: &Value, session: &str) -> &'a dyn Host {
    let named = state["hosts"][session].as_str();
    let found = roster.iter().find(|host| Some(host.name()) == named);
    *found.unwrap_or(&roster[0])
}

pub fn caught_up(roster: &Hosts, runs: &Path, run: &str) -> Result<Log, String> {
    let (_, state) = runs::find(runs, run)?;
    let log = Log::open(runs, run);
    let sessions = state["sessions"].as_array().into_iter().flatten();
    for session in sessions.filter_map(Value::as_str) {
        let host = host_of(roster, &state, session);
        for batch in host.events(session, &|name| log.position(name)) {
            let parent = batch.parent.as_deref();
            log.append(&batch.session, parent, &batch.events, batch.position)?;
        }
    }
    Ok(log)
}

pub fn copy(roster: &Hosts, runs: &Path, run: &str) {
    if let Err(problem) = caught_up(roster, runs, run) {
        eprintln!("warning: can't copy the run's events: {problem}");
    }
}

fn line(figures: &Figures) -> String {
    let Figures {
        session,
        events,
        gaps,
        shortened,
        kept,
        length,
    } = figures;
    let share = (kept * 100).checked_div(*length);
    let share = share.map_or("no result text".to_string(), |share| {
        format!("{share}% of result text kept")
    });
    format!("{session}: {events} events, {gaps} gaps, {shortened} results shortened, {share}")
}

pub fn figures(roster: &Hosts, runs: &Path, run: &str) -> Outcome {
    let log = caught_up(roster, runs, run)?;
    let mut out = String::new();
    for figures in log.figures()? {
        let _ = writeln!(out, "{}", line(&figures));
    }
    Ok(out)
}
