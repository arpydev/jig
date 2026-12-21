use crate::schedule::{blocked_by_dependency, brief, py, stage_a_over, tickets, STEPS};
use serde_json::Map;
use serde_json::Value;
use std::fmt::Write;
use std::path::Path;

const NOTE_KINDS: [(&str, &str); 4] = [
    ("pr", "Draft PR"),
    ("agreed", "Agreed with the developer"),
    ("open", "Open items"),
    ("ships", "Ships with"),
];

pub fn level(ledger: &Path) -> Result<u32, String> {
    let Ok(text) = std::fs::read_to_string(ledger) else {
        return Ok(0);
    };
    let marker = "**Current autonomy level: ";
    let start = text
        .find(marker)
        .ok_or(format!("{} has no autonomy level line", ledger.display()))?
        + marker.len();
    let digits: String = text[start..]
        .chars()
        .take_while(char::is_ascii_digit)
        .collect();
    digits
        .parse()
        .map_err(|_| format!("{} has no autonomy level line", ledger.display()))
}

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

fn step_lines(out: &mut String, state: &Value) {
    out.push_str("\nSteps (a skipped step keeps its reason for the grader):\n");
    for (key, label) in STEPS {
        let step = &state["steps"][key];
        let current = step
            .get("state")
            .and_then(Value::as_str)
            .unwrap_or("pending");
        let reason = step.get("reason").and_then(Value::as_str).unwrap_or("");
        let _ = writeln!(out, "  [{current}] {key}, step {label}{}", suffix(reason));
    }
}

fn note_lines(out: &mut String, state: &Value) {
    let notes = state
        .get("notes")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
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

pub fn status_output(spec: &str, state: &Value, level: u32, runs: &Path) -> String {
    let all = tickets(state);
    let mut out = format!(
        "Run {spec}: integration branch {} (worktree {}), autonomy level {level}\n",
        py(&state["branch"]),
        py(&state["worktree"])
    );
    ticket_lines(&mut out, &all);
    step_lines(&mut out, state);
    note_lines(&mut out, state);
    let _ = writeln!(
        out,
        "\nRecords: {}, {}, friction log {spec}.md",
        runs.join(format!("{spec}-agents.md")).display(),
        runs.join(format!("{spec}-decisions.md")).display()
    );
    if stage_a_over(&all) && state["steps"]["review"]["state"] == "pending" {
        let _ = writeln!(
            out,
            "\nStage A is over. If this session built the tickets, start a fresh one:\n  {}",
            brief(spec, "review")
        );
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::repo::testing::scratch;
    use serde_json::json;
    use std::path::PathBuf;

    #[test]
    fn the_level_is_read_from_the_ledger_and_is_zero_without_one() {
        let dir = scratch("level");
        assert_eq!(level(&dir.join("grades.md")), Ok(0));
        std::fs::write(dir.join("grades.md"), "x\n**Current autonomy level: 2.**\n").unwrap();
        assert_eq!(level(&dir.join("grades.md")), Ok(2));
    }

    #[test]
    fn a_ledger_without_the_level_line_is_an_error() {
        let dir = scratch("nolevel");
        std::fs::write(dir.join("grades.md"), "nothing\n").unwrap();
        assert!(level(&dir.join("grades.md")).is_err());
    }

    #[test]
    fn status_lists_tickets_with_why_steps_notes_and_records() {
        let state = json!({"branch": "int", "worktree": "/w", "tickets": {
            "1": {"title": "A", "status": "blocked", "blockedWhy": "needs a decision", "blockedBy": []},
            "2": {"title": "B", "status": "pending", "blockedBy": ["1"]}},
            "steps": {"explore": {"state": "skipped", "reason": "small"}, "review": {"state": "pending"}},
            "notes": [{"kind": "open", "text": "one"}]});
        let text = status_output("s", &state, 2, &PathBuf::from("/runs"));
        let expected = "Run s: integration branch int (worktree /w), autonomy level 2\n\nTickets:\n  1 blocked: needs a decision - A\n  2 pending: behind a blocked ticket - B\n\nSteps (a skipped step keeps its reason for the grader):\n  [skipped] explore, step 2: exploration subagent (optional): small\n  [pending] tickets, step 4-6: implement and merge every ticket\n  [pending] review, step 7: review-change, triage and fixes\n  [pending] e2e, step 7: the full end-to-end suite on the integration branch\n  [pending] grade, step 7b: grade every ticket\n  [pending] pr, step 8: PR ready for review, or tickets resolved\n  [pending] cleanup, step 9: remove the worktrees\n  [pending] retro, step 10: the retro\n\nOpen items:\n  - one\n\nRecords: /runs/s-agents.md, /runs/s-decisions.md, friction log s.md\n\nStage A is over. If this session built the tickets, start a fresh one:\n  Continue implement-spec for run s at review (step 7: review-change, triage and fixes). Run `python3 ~/.claude/skills/implement-spec/scripts/drive.py status s` and follow it.\n";
        assert_eq!(text, expected);
    }
}
