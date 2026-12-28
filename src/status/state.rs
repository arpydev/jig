use crate::gate::waiting_phase;
use crate::runs::{Kind, PHASES};
use crate::schedule::{stage_a_over, tickets, STEPS};
use serde_json::Value;

pub const ABOUT: &str = "Lists every run of this project as JSON, most recently changed first, writing nothing. States: in-session, waiting (for your yes), ready (needs a fresh session), finished, unknown. in-session can include a session that died, because the saved run can't tell.";

pub const UNKNOWN: &str = "unknown";

pub fn finished_at(state: &Value) -> Option<&Value> {
    let saved = ["finishedAt", "finished"]
        .into_iter()
        .map(|key| &state[key]);
    saved.into_iter().find(|value| value.is_string())
}

pub fn of(kind: Kind, state: &Value, waits: bool) -> &'static str {
    if finished_at(state).is_some() {
        return "finished";
    }
    match kind {
        Kind::Ticket => ticket(state),
        Kind::Spec => spec(state, waits),
    }
}

fn ticket(state: &Value) -> &'static str {
    if !state["owner"]["host"].is_string() {
        return UNKNOWN;
    }
    match waiting_phase(state) {
        Err(_) => UNKNOWN,
        Ok(Some(_)) => "waiting",
        Ok(None) if live(state) => "in-session",
        Ok(None) => "ready",
    }
}

fn settled(state: &Value, step: &str) -> bool {
    let saved = state["steps"][step]["state"].as_str();
    matches!(saved, Some("done" | "skipped"))
}

fn spec(state: &Value, waits: bool) -> &'static str {
    let mut required = STEPS.iter().filter(|(step, _)| *step != "explore");
    if required.all(|(step, _)| settled(state, step)) {
        "finished"
    } else if waits {
        "waiting"
    } else if stage_a_over(&tickets(state)) && !settled(state, "review") {
        UNKNOWN
    } else if state["sessions"].as_array().is_some_and(|s| !s.is_empty()) {
        "in-session"
    } else {
        UNKNOWN
    }
}

fn lists(state: &Value, key: &str, session: &Value) -> bool {
    state[key].as_array().is_some_and(|a| a.contains(session))
}

fn reopened(state: &Value) -> bool {
    let place = |phase: &Value| PHASES.iter().position(|p| phase == p);
    let current = place(&state["phase"]);
    let later = |ran: &Value| {
        let names = ran.as_array().into_iter().flatten();
        names.filter_map(place).any(|at| Some(at) > current)
    };
    state["phases_of"]
        .as_object()
        .is_some_and(|all| all.values().any(later))
}

pub fn live_sessions(state: &Value) -> Vec<&str> {
    let sessions = state["sessions"].as_array().map_or(&[][..], Vec::as_slice);
    let reopened = reopened(state);
    let is_live = |(at, session): &(usize, &Value)| {
        let last = at + 1 == sessions.len();
        let ran = &state["phases_of"][session.as_str().unwrap_or_default()];
        let joined = ran.as_array().map_or(last, |names| {
            names.contains(&state["phase"]) && (last || !reopened)
        });
        lists(state, "stay", session) || joined && !lists(state, "ended_sessions", session)
    };
    let live = sessions.iter().enumerate().filter(is_live);
    live.map(|(_, session)| session.as_str().unwrap_or_default())
        .collect()
}

pub fn live(state: &Value) -> bool {
    !live_sessions(state).is_empty()
}
