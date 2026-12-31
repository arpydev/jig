use super::log::{Figures, Log};
use super::{Body, Event};
use crate::cli::Outcome;
use crate::launch::{said_on_page, Host, Hosts};
use crate::runs;
use serde_json::Value;
use std::fmt::Write as _;
use std::path::Path;

fn host_of<'a>(roster: &'a Hosts, state: &Value, session: &str) -> &'a dyn Host {
    let named = state["hosts"][session].as_str();
    let found = roster.iter().find(|host| Some(host.name()) == named);
    *found.unwrap_or(&roster[0])
}

fn from_page(run_data: &Path, event: &mut Event) {
    let Body::Message(text) = &mut event.body else {
        return;
    };
    let author = event.facts.get("author").and_then(Value::as_str);
    if !matches!(author, None | Some("developer")) {
        return;
    }
    if let Some(words) = said_on_page(run_data, text) {
        *text = words;
        event.facts.insert("author".to_string(), "developer".into());
    }
}

pub fn caught_up(roster: &Hosts, runs: &Path, run: &str) -> Result<Log, String> {
    let (_, state) = runs::find(runs, run)?;
    let log = Log::open(runs, run);
    let sessions = state["sessions"].as_array().into_iter().flatten();
    for session in sessions.filter_map(Value::as_str) {
        let host = host_of(roster, &state, session);
        for mut batch in host.events(session, &|name| log.position(name)) {
            if let (None, Some(run_data)) = (&batch.parent, runs.parent()) {
                for event in &mut batch.events {
                    from_page(run_data, event);
                }
            }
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
