use crate::gate::waiting_phase;
use crate::runs::{Kind, PHASES};
use crate::schedule::{stage_a_over, tickets, STEPS};
use serde_json::Value;

pub const ABOUT: &str = "Lists every run of this project as JSON, most recently changed first, writing nothing. States: in-session, waiting (for your yes), ready (needs a fresh session), finished, unknown. in-session can include a session that died, because the saved run can't tell.";

pub const UNKNOWN: &str = "unknown";

pub fn of(kind: Kind, state: &Value) -> &'static str {
    match kind {
        Kind::Ticket => ticket(state),
        Kind::Spec => spec(state),
    }
}

fn ticket(state: &Value) -> &'static str {
    if state["finished"].is_string() {
        return "finished";
    }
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

fn spec(state: &Value) -> &'static str {
    let mut required = STEPS.iter().filter(|(step, _)| *step != "explore");
    if required.all(|(step, _)| settled(state, step)) {
        "finished"
    } else if stage_a_over(&tickets(state)) && state["steps"]["review"]["state"] == "pending" {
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

pub fn live(state: &Value) -> bool {
    let sessions = state["sessions"].as_array().map_or(&[][..], Vec::as_slice);
    let reopened = reopened(state);
    sessions.iter().enumerate().any(|(at, session)| {
        let last = at + 1 == sessions.len();
        let ran = &state["phases_of"][session.as_str().unwrap_or_default()];
        let joined = ran.as_array().map_or(last, |names| {
            names.contains(&state["phase"]) && (last || !reopened)
        });
        lists(state, "stay", session) || joined && !lists(state, "ended_sessions", session)
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn each_saved_run_has_the_one_state_it_supports() {
        let claude = json!({"host": "claude"});
        let waiting = json!({"phase": "plan", "status": "waiting"});
        let base = json!({"phase": "plan", "sessions": ["a"], "owner": claude});
        let with = |key: &str, value: Value| {
            let mut state = base.clone();
            state[key] = value;
            state
        };
        let tickets = |status: &str| json!({"1": {"status": status, "blockedBy": []}});
        let steps = |state: &str| {
            let all = STEPS.iter();
            Value::Object(
                all.map(|(k, _)| ((*k).to_string(), json!({ "state": state })))
                    .collect(),
            )
        };
        let spec = |status: &str, state: &str, sessions: Value| json!({"tickets": tickets(status), "steps": steps(state), "sessions": sessions});
        for (kind, state, expected) in [
            (Kind::Ticket, base.clone(), "in-session"),
            (Kind::Ticket, with("checkpoint", waiting), "waiting"),
            (Kind::Ticket, with("ended_sessions", json!(["a"])), "ready"),
            (
                Kind::Ticket,
                with("finished", json!("2026-12-01")),
                "finished",
            ),
            (Kind::Ticket, with("owner", Value::Null), "unknown"),
            (
                Kind::Ticket,
                with("checkpoint", json!({"status": "?"})),
                "unknown",
            ),
            (
                Kind::Spec,
                spec("running", "pending", json!(["a"])),
                "in-session",
            ),
            (
                Kind::Spec,
                spec("merged", "pending", json!(["a"])),
                "unknown",
            ),
            (Kind::Spec, spec("merged", "skipped", json!([])), "finished"),
            (Kind::Spec, spec("running", "pending", json!([])), "unknown"),
        ] {
            assert_eq!(of(kind, &state), expected, "{state}");
        }
    }
}
