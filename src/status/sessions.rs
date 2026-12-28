use super::state::{live_sessions, UNKNOWN};
use crate::events::{Log, Member};
use crate::runs::Kind;
use serde_json::{json, Value};
use std::collections::HashSet;

fn live<'a>(kind: Kind, saved: &'a Value, state: &str) -> Vec<&'a str> {
    if state == "finished" {
        return Vec::new();
    }
    match kind {
        Kind::Ticket => live_sessions(saved),
        Kind::Spec => {
            let last = saved["sessions"].as_array().and_then(|all| all.last());
            last.and_then(Value::as_str).into_iter().collect()
        }
    }
}

fn working_under(live: &[&str], members: &[Member]) -> usize {
    let mut seen: HashSet<&str> = live.iter().copied().collect();
    let mut parents = live.to_vec();
    let mut working = 0;
    while let Some(parent) = parents.pop() {
        for member in members {
            if member.parent.as_deref() == Some(parent) && seen.insert(&member.session) {
                working += usize::from(!member.ended);
                parents.push(&member.session);
            }
        }
    }
    working
}

pub fn counts(log: &Log, kind: Kind, saved: &Value, state: &str) -> Result<Value, String> {
    if state == UNKNOWN {
        return Ok(Value::Null);
    }
    let live = live(kind, saved, state);
    if live.is_empty() {
        return Ok(json!({"working": 0, "waiting": 0}));
    }
    let under = working_under(&live, &log.members()?);
    let waiting = if state == "waiting" { live.len() } else { 0 };
    Ok(json!({"working": live.len() - waiting + under, "waiting": waiting}))
}
