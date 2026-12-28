use super::state::{self, live_sessions, UNKNOWN};
use crate::events::{Log, Member};
use crate::runs::Kind;
use serde_json::{json, Value};
use std::collections::HashSet;

const WORKING: &str = "in-session";
const WAITING: &str = "waiting";
const FINISHED: &str = "finished";

pub struct Node {
    pub session: String,
    pub parent: Option<String>,
    pub state: &'static str,
}

fn live(kind: Kind, saved: &Value) -> Vec<&str> {
    if state::of(kind, saved, false) == "finished" {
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

fn names<'a>(saved: &'a Value, key: &str) -> Vec<&'a str> {
    let all = saved[key].as_array().into_iter().flatten();
    all.filter_map(Value::as_str).collect()
}

fn of_member(member: Option<&Member>) -> &'static str {
    let waits = member.is_some_and(|member| member.ended || member.asking);
    if waits {
        WAITING
    } else {
        WORKING
    }
}

fn joined(saved: &Value, live: &[&str], members: &[Member]) -> Vec<Node> {
    let sessions = names(saved, "sessions");
    let helpers = names(saved, "helpers");
    let node = |(at, session): (usize, &&str)| {
        let member = members.iter().find(|member| member.session == *session);
        let starter = member.and_then(|member| member.started_by.as_deref());
        let parent =
            starter.filter(|starter| helpers.contains(session) && sessions[..at].contains(starter));
        let state = if live.contains(session) {
            of_member(member)
        } else {
            FINISHED
        };
        Node {
            session: (*session).to_string(),
            parent: parent.map(str::to_string),
            state,
        }
    };
    sessions.iter().enumerate().map(node).collect()
}

fn subagent(member: &Member, parent: &str, working: bool) -> Node {
    Node {
        session: member.session.clone(),
        parent: Some(parent.to_string()),
        state: if working && !member.ended {
            WORKING
        } else {
            FINISHED
        },
    }
}

fn add_subagents(nodes: &mut Vec<Node>, live: &[&str], members: &[Member]) {
    let mut seen: HashSet<String> = nodes.iter().map(|node| node.session.clone()).collect();
    let mut parents: Vec<(String, bool)> = nodes
        .iter()
        .map(|node| (node.session.clone(), live.contains(&node.session.as_str())))
        .collect();
    let mut next = 0;
    while let Some((parent, working)) = parents.get(next).cloned() {
        next += 1;
        for member in members {
            if member.parent.as_deref() == Some(&parent) && seen.insert(member.session.clone()) {
                nodes.push(subagent(member, &parent, working));
                parents.push((member.session.clone(), working));
            }
        }
    }
}

fn wait(nodes: &mut [Node]) {
    let working = nodes.iter_mut().filter(|node| node.state == WORKING);
    for node in working {
        node.state = WAITING;
    }
}

pub fn tree(log: &Log, kind: Kind, saved: &Value) -> Result<Vec<Node>, String> {
    let members = log.members()?;
    let live = live(kind, saved);
    let mut nodes = joined(saved, &live, &members);
    if state::of(kind, saved, false) == WAITING {
        wait(&mut nodes);
    }
    add_subagents(&mut nodes, &live, &members);
    Ok(nodes)
}

pub fn counts(log: &Log, kind: Kind, saved: &Value, state: &str) -> Result<Value, String> {
    if state == UNKNOWN {
        return Ok(Value::Null);
    }
    if live(kind, saved).is_empty() {
        return Ok(json!({"working": 0, "waiting": 0}));
    }
    let mut nodes = tree(log, kind, saved)?;
    if state == WAITING {
        wait(&mut nodes);
    }
    let count = |state| nodes.iter().filter(|node| node.state == state).count();
    Ok(json!({"working": count(WORKING), "waiting": count(WAITING)}))
}
