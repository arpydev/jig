use crate::repo::shown_home;
use serde_json::Value;
use std::fmt::Write as _;

fn text<'a>(record: &'a Value, key: &str) -> &'a str {
    record[key].as_str().unwrap_or_default()
}

fn short(record: &Value, key: &str) -> String {
    text(record, key).chars().take(7).collect()
}

fn listed(value: &Value) -> String {
    let names = value.as_array().into_iter().flatten();
    names
        .filter_map(Value::as_str)
        .collect::<Vec<_>>()
        .join(", ")
}

fn header(run: &str, state: &Value) -> String {
    let sessions = Some(listed(&state["sessions"])).filter(|names| !names.is_empty());
    format!(
        "# {run}: implementer agents\n\n\
         Written by `drive.py` from `{run}-state.json`. Integration branch `{}`, cut from `{}` at {}.\n\n\
         Orchestrating sessions: {}. Transcripts are in \
         `{}/projects/<project>/<session-id>/subagents/agent-<agent-id>.jsonl`.\n\n\
         | Ticket | Branch | Agent IDs | Base | Status | Merged |\n|---|---|---|---|---|---|\n",
        text(state, "branch"),
        text(state, "base"),
        short(state, "baseCommit"),
        sessions.as_deref().unwrap_or("not recorded"),
        shown_home()
    )
}

pub fn file(run: &str, state: &Value) -> String {
    let mut out = header(run, state);
    for (id, ticket) in state["tickets"].as_object().into_iter().flatten() {
        let _ = writeln!(
            out,
            "| {id} {} | {} | {} | {} | {} | {} |",
            text(ticket, "title"),
            text(ticket, "branch"),
            listed(&ticket["agents"]),
            short(ticket, "baseCommit"),
            text(ticket, "status"),
            short(ticket, "merged")
        );
    }
    let work = state["work"].as_array().map_or(&[][..], Vec::as_slice);
    if !work.is_empty() {
        out += "\nOther work (not a ticket):\n\n| Work | Agent ID |\n|---|---|\n";
    }
    for done in work {
        let _ = writeln!(out, "| {} | {} |", text(done, "label"), text(done, "agent"));
    }
    out
}
