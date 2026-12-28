use super::{autonomy::waits, Status};
use crate::schedule::{
    blocked_by_dependency, brief, next_actions, py, stage_a_over, tickets, Next, STEPS,
};
use crate::transition::waits_for_yes;
use serde_json::{json, Map, Value};
use std::fmt::Write;
use std::path::PathBuf;

const NOTE_KINDS: [(&str, &str); 4] = [
    ("pr", "Draft PR"),
    ("agreed", "Agreed with the developer"),
    ("open", "Open items"),
    ("ships", "Ships with"),
];

fn suffix(text: &str) -> String {
    if text.is_empty() {
        String::new()
    } else {
        format!(": {text}")
    }
}

fn ticket_lines(out: &mut String, all: &Map<String, Value>) {
    out.push_str("\nTickets:\n");
    let stuck = blocked_by_dependency(all);
    for (id, t) in all {
        let why = t.get("blockedWhy").and_then(Value::as_str).unwrap_or("");
        let extra = if !why.is_empty() {
            why
        } else if stuck.contains(id) {
            "behind a blocked ticket"
        } else {
            ""
        };
        let _ = writeln!(
            out,
            "  {id} {}{} - {}",
            py(&t["status"]),
            suffix(extra),
            py(&t["title"])
        );
    }
}

fn step_state(state: &Value, step: &str) -> String {
    state["steps"][step]["state"]
        .as_str()
        .unwrap_or("pending")
        .to_string()
}

fn step_lines(out: &mut String, state: &Value) {
    out.push_str("\nSteps (a skipped step keeps its reason for the grader):\n");
    for (key, label) in STEPS {
        let reason = state["steps"][key]["reason"].as_str().unwrap_or("");
        let current = step_state(state, key);
        let _ = writeln!(out, "  [{current}] {key}, step {label}{}", suffix(reason));
    }
}

fn note_lines(out: &mut String, state: &Value) {
    let notes = state["notes"].as_array().map_or(&[][..], Vec::as_slice);
    for (kind, label) in NOTE_KINDS {
        let texts: Vec<String> = notes
            .iter()
            .filter(|n| n["kind"] == kind)
            .map(|n| format!("  - {}", py(&n["text"])))
            .collect();
        if !texts.is_empty() {
            let _ = writeln!(out, "\n{label}:\n{}", texts.join("\n"));
        }
    }
}

fn record(status: &Status, name: &str) -> PathBuf {
    status.runs.join(format!("{}{name}", status.run))
}

pub fn text(status: &Status) -> String {
    let (run, state) = (&status.run, &status.state);
    let all = tickets(state);
    let mut out = format!(
        "Run {run}: integration branch {} (worktree {}), autonomy level {}\n",
        py(&state["branch"]),
        py(&state["worktree"]),
        status.level
    );
    ticket_lines(&mut out, &all);
    step_lines(&mut out, state);
    note_lines(&mut out, state);
    let _ = writeln!(
        out,
        "\nRecords: {}, {}, friction log {run}.md",
        record(status, "-agents.md").display(),
        record(status, "-decisions.md").display()
    );
    if stage_a_over(&all) && step_state(state, "review") == "pending" {
        let _ = writeln!(
            out,
            "\nStage A is over. If this session built the tickets, start a fresh one:\n  {}",
            brief(run, "review")
        );
    }
    out
}

fn ticket_json(id: &str, t: &Value, all: &Map<String, Value>, behind: bool) -> Value {
    let blockers: Vec<&str> = t["blockedBy"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .collect();
    let unmerged = |b: &&str| all[*b]["status"] != "merged";
    json!({
        "id": id,
        "title": t["title"],
        "status": t["status"],
        "blockedBy": blockers,
        "waitingFor": blockers.iter().copied().filter(unmerged).collect::<Vec<_>>(),
        "behindBlocked": behind,
        "blockedWhy": t["blockedWhy"],
        "branch": t["branch"],
        "worktree": t["worktree"],
    })
}

fn next_json(next: &Next) -> Value {
    match next {
        Next::Start(id) => json!({"action": "start", "ticket": id}),
        Next::Fix(id) => json!({"action": "fix", "ticket": id}),
        Next::Merge(id) => json!({"action": "merge", "ticket": id}),
        Next::ResolveConflict(id) => json!({"action": "resolve-conflict", "ticket": id}),
        Next::Wait(id) => json!({"action": "wait", "ticket": id}),
        Next::Step(step) => json!({"action": "step", "step": step}),
    }
}

fn approval(next: &Next, status: &Status) -> Option<Value> {
    let level = status.level;
    let asks = |id: &str| {
        let ticket = &status.state["tickets"][id];
        waits_for_yes(&status.main, ticket, waits("merge", level))
    };
    match next {
        Next::Merge(id) if asks(id) => Some(json!({"checkpoint": "merge", "ticket": id})),
        Next::Step("pr") if waits("pr-ready", level) => Some(json!({"checkpoint": "pr-ready"})),
        _ => None,
    }
}

pub fn json(status: &Status) -> Value {
    let state = &status.state;
    let all = tickets(state);
    let stuck = blocked_by_dependency(&all);
    let next = next_actions(state, status.implementers);
    let step = |(id, label): &(&str, &str)| json!({"id": id, "label": label, "state": step_state(state, id), "reason": state["steps"][*id]["reason"]});
    json!({
        "kind": "spec",
        "branch": state["branch"],
        "worktree": state["worktree"],
        "tickets": all.iter().map(|(id, t)| ticket_json(id, t, &all, stuck.contains(id))).collect::<Vec<_>>(),
        "steps": STEPS.iter().map(step).collect::<Vec<_>>(),
        "notes": state["notes"].as_array().cloned().unwrap_or_default(),
        "approvals": next.iter().filter_map(|n| approval(n, status)).collect::<Vec<_>>(),
        "next": next.iter().map(next_json).collect::<Vec<_>>(),
        "records": {
            "agents": record(status, "-agents.md"),
            "decisions": record(status, "-decisions.md"),
            "frictionLog": record(status, ".md"),
        },
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn status_lists_tickets_with_why_steps_notes_and_records() {
        let state = json!({"branch": "int", "worktree": "/w", "tickets": {
            "1": {"title": "A", "status": "blocked", "blockedWhy": "needs a decision", "blockedBy": []},
            "2": {"title": "B", "status": "pending", "blockedBy": ["1"]}},
            "steps": {"explore": {"state": "skipped", "reason": "small"}, "review": {"state": "pending"}},
            "notes": [{"kind": "open", "text": "one"}]});
        let text = text(&Status {
            run: "s".to_string(),
            kind: crate::runs::Kind::Spec,
            state,
            level: 2,
            implementers: 1,
            runs: PathBuf::from("/runs"),
            main: PathBuf::from("/repo"),
        });
        let expected = "Run s: integration branch int (worktree /w), autonomy level 2\n\nTickets:\n  1 blocked: needs a decision - A\n  2 pending: behind a blocked ticket - B\n\nSteps (a skipped step keeps its reason for the grader):\n  [skipped] explore, step 2: exploration subagent (optional): small\n  [pending] tickets, step 4-6: implement and merge every ticket\n  [pending] review, step 7: review-change, triage and fixes\n  [pending] e2e, step 7: the full end-to-end suite on the integration branch\n  [pending] grade, step 7b: grade every ticket\n  [pending] pr, step 8: PR ready for review, or tickets resolved\n  [pending] cleanup, step 9: remove the worktrees\n  [pending] retro, step 10: the retro\n\nOpen items:\n  - one\n\nRecords: /runs/s-agents.md, /runs/s-decisions.md, friction log s.md\n\nStage A is over. If this session built the tickets, start a fresh one:\n  Continue implement-spec for run s at review (step 7: review-change, triage and fixes). Run `python3 ~/.claude/skills/implement-spec/scripts/drive.py join s`, then `~/.jig/bin/jig status s --spec`, and follow it.\n";
        assert_eq!(text, expected);
    }
}
