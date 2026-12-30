use super::copy::{caught_up, copy};
use super::log::Log;
use crate::cli::{say, Failure, Outcome};
use crate::launch::Hosts;
use crate::runs;
use serde_json::Value;
use std::fmt::Write as _;
use std::path::Path;
use std::thread::sleep;
use std::time::Duration;

const POLL: Duration = Duration::from_secs(1);

#[derive(Default)]
struct Ask<'a> {
    session: Option<&'a str>,
    after: Option<&'a str>,
    follow: bool,
}

fn asked(args: &[String]) -> Option<Ask<'_>> {
    let mut ask = Ask::default();
    let mut args = args.iter().map(String::as_str);
    while let Some(arg) = args.next() {
        match arg {
            "--session" if ask.session.is_none() => ask.session = Some(args.next()?),
            "--after" if ask.after.is_none() => ask.after = Some(args.next()?),
            "--follow" => ask.follow = true,
            _ => return None,
        }
    }
    let one_session = ask.follow || ask.after.is_some();
    (ask.session.is_some() || !one_session).then_some(ask)
}

fn text(events: &[Value]) -> String {
    let mut out = String::new();
    for event in events {
        let _ = writeln!(out, "{event}");
    }
    out
}

fn moment(event: &Value) -> &str {
    let time = event["time"].as_str().unwrap_or_default();
    time.trim_end_matches('Z')
}

fn note_if_empty(session: &str, events: &[Value]) {
    if events.is_empty() {
        eprintln!("session {session} has no saved events");
    }
}

fn joined(state: &Value) -> impl Iterator<Item = &str> {
    let sessions = state["sessions"].as_array().into_iter().flatten();
    sessions.filter_map(Value::as_str)
}

fn of_run(log: &Log, state: &Value) -> Result<Vec<Value>, String> {
    for session in joined(state) {
        note_if_empty(session, &log.of_session(session)?.unwrap_or_default());
    }
    let mut events = log.events()?;
    events.sort_by(|a, b| moment(a).cmp(moment(b)));
    Ok(events)
}

pub fn place_after(events: &[Value], after: Option<&str>) -> Option<usize> {
    let Some(after) = after else {
        return Some(0);
    };
    let found = events.iter().position(|event| event["id"] == after);
    found.map(|at| at + 1)
}

pub fn print(roster: &Hosts, runs: &Path, run: &str, args: &[String]) -> Outcome {
    let ask = asked(args).ok_or(Failure::Usage)?;
    let (_, state) = runs::find(runs, run)?;
    copy(roster, runs, run);
    let log = Log::open(runs, run);
    let Some(session) = ask.session else {
        return Ok(text(&of_run(&log, &state)?));
    };
    let saved = log.of_session(session)?;
    if saved.is_none() && !joined(&state).any(|known| known == session) {
        return Err(format!("no session {session} in run {run}").into());
    }
    let mut events = saved.unwrap_or_default();
    note_if_empty(session, &events);
    let mut printed = place_after(&events, ask.after).ok_or_else(|| {
        let after = ask.after.unwrap_or_default();
        format!("no saved event {after} in session {session}")
    })?;
    loop {
        say(&text(events.get(printed..).unwrap_or_default()))?;
        if !ask.follow {
            return Ok(String::new());
        }
        printed = events.len();
        sleep(POLL);
        events = caught_up(roster, runs, run)?
            .of_session(session)?
            .unwrap_or_default();
    }
}
