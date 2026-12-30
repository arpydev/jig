use super::routes::Reply;
use crate::events::{self, place_after, Log};
use crate::launch::Hosts;
use crate::repo::Settings;
use crate::runs::{self, Kind};
use crate::status::{finished_at, run_state, tree, Node};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};

const TO_THE_SECOND: usize = "2026-01-01T00:00:00".len();

struct Run {
    kind: Kind,
    saved: Value,
    state: &'static str,
    log: Log,
}

fn folder(checkout: &Path) -> Result<PathBuf, String> {
    Settings::load(checkout)?.runs()
}

fn caught_up(roster: &Hosts, checkout: &Path, run: &str) -> Result<Run, String> {
    let runs = folder(checkout)?;
    let (kind, saved) = runs::find(&runs, run)?;
    events::copy(roster, &runs, run);
    let log = Log::open(&runs, run);
    let (state, _) = run_state(checkout, run, kind, &saved)?;
    Ok(Run {
        kind,
        saved,
        state,
        log,
    })
}

fn context(saved: &Value, node: &str, root: &str) -> Value {
    let agents = saved["stats"][root]["agents"].as_array();
    let mut agents = agents.into_iter().flatten();
    let found = agents.find(|agent| agent["id"] == node);
    found.map_or(Value::Null, |agent| agent["tokens"]["peak"].clone())
}

fn latest(rows: &[Value], key: &str) -> Value {
    let found = rows.iter().rev().find(|row| row[key].is_string());
    found.map_or(Value::Null, |row| row[key].clone())
}

fn owner<'a>(saved: &Value, nodes: &'a [Node], node: &'a Node) -> &'a str {
    let sessions = saved["sessions"].as_array().map_or(&[][..], Vec::as_slice);
    let mut at = node;
    while !sessions.iter().any(|session| *session == at.session) {
        let parent = at.parent.as_deref();
        let Some(parent) = nodes
            .iter()
            .find(|node| Some(node.session.as_str()) == parent)
        else {
            break;
        };
        at = parent;
    }
    &at.session
}

fn shown(run: &Run, nodes: &[Node], node: &Node) -> Result<Value, String> {
    let saved = &run.saved;
    let owner = owner(saved, nodes, node);
    let rows = run.log.of_session(&node.session)?.unwrap_or_default();
    let phases = saved["phases_of"][&node.session].as_array();
    Ok(json!({
        "session": node.session,
        "parent": node.parent,
        "state": node.state,
        "phases": phases.cloned().unwrap_or_default(),
        "host": saved["hosts"][owner],
        "model": latest(&rows, "model"),
        "folder": latest(&rows, "folder"),
        "context": context(saved, &node.session, owner),
    }))
}

fn listed(run: &Run) -> Result<Value, String> {
    let nodes = tree(&run.log, run.kind, &run.saved, run.state)?;
    let sessions = nodes.iter().map(|node| shown(run, &nodes, node));
    let sessions: Vec<Value> = sessions.collect::<Result<_, _>>()?;
    Ok(json!({ "sessions": sessions }))
}

fn reply(made: Result<Value, String>) -> Reply {
    match made {
        Ok(value) => Reply::json(value.to_string().into_bytes()),
        Err(why) => Reply::text(404, why),
    }
}

pub fn sessions(roster: &Hosts, checkout: &Path, run: &str) -> Reply {
    reply(caught_up(roster, checkout, run).and_then(|run| listed(&run)))
}

fn drop_later(events: &mut Vec<Value>, finish: &str) {
    let finish = finish.get(..TO_THE_SECOND).unwrap_or(finish);
    let mut has_read = false;
    events.retain(|event| {
        has_read |= event["event"] != "gap";
        if !has_read {
            return true;
        }
        let time = event["time"].as_str().unwrap_or_default();
        time.get(..finish.len()).unwrap_or(time) <= finish
    });
}

fn conversation(run: &Run, session: &str, after: Option<&str>) -> Result<Value, String> {
    let nodes = tree(&run.log, run.kind, &run.saved, run.state)?;
    if !nodes.iter().any(|node| node.session == session) {
        return Err(format!("no session {session} in this run"));
    }
    let mut events = run.log.of_session(session)?.unwrap_or_default();
    if let Some(finish) = finished_at(&run.saved).and_then(Value::as_str) {
        drop_later(&mut events, finish);
    }
    let place = place_after(&events, after);
    let after = after.filter(|_| place.is_some());
    let new = events.get(place.unwrap_or(0)..).unwrap_or_default();
    Ok(json!({"session": session, "after": after, "events": new}))
}

pub fn session(
    roster: &Hosts,
    checkout: &Path,
    run: &str,
    session: &str,
    after: Option<&str>,
) -> Reply {
    reply(caught_up(roster, checkout, run).and_then(|run| conversation(&run, session, after)))
}
