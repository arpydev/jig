use serde_json::{Map, Value};
use std::collections::BTreeSet;
use std::fmt::Write;

const ACTIVE: [&str; 4] = ["running", "issues", "pass", "conflict"];
const WORKING: [&str; 3] = ["running", "issues", "conflict"];
const INDEX_FILES: [&str; 2] = ["README.md", "GLOSSARY.md"];
const MAX_FIXES: u32 = 2;
pub const STEPS: [(&str, &str); 8] = [
    ("explore", "2: exploration subagent (optional)"),
    ("tickets", "4-6: implement and merge every ticket"),
    ("review", "7: review-change, triage and fixes"),
    (
        "e2e",
        "7: the full end-to-end suite on the integration branch",
    ),
    ("grade", "7b: grade every ticket"),
    ("pr", "8: PR ready for review, or tickets resolved"),
    ("cleanup", "9: remove the worktrees"),
    ("retro", "10: the retro"),
];

pub fn py(value: &Value) -> String {
    match value {
        Value::String(s) => s.clone(),
        Value::Null => "None".to_string(),
        other => other.to_string(),
    }
}

fn status(ticket: &Value) -> &str {
    ticket.get("status").and_then(Value::as_str).unwrap_or("")
}

fn strings<'a>(ticket: &'a Value, key: &str) -> Vec<&'a str> {
    ticket
        .get(key)
        .and_then(Value::as_array)
        .map_or_else(Vec::new, |a| a.iter().filter_map(Value::as_str).collect())
}

pub fn tickets(state: &Value) -> Map<String, Value> {
    state
        .get("tickets")
        .and_then(Value::as_object)
        .cloned()
        .unwrap_or_default()
}

pub fn blocked_by_dependency(tickets: &Map<String, Value>) -> BTreeSet<String> {
    let mut out = BTreeSet::new();
    let mut changed = true;
    while changed {
        changed = false;
        for (id, ticket) in tickets {
            if !out.contains(id)
                && status(ticket) == "pending"
                && strings(ticket, "blockedBy").iter().any(|b| {
                    out.contains(*b) || tickets.get(*b).is_some_and(|t| status(t) == "blocked")
                })
            {
                out.insert(id.clone());
                changed = true;
            }
        }
    }
    out
}

fn overlaps(a: &Value, b: &Value) -> bool {
    let (ta, tb) = (strings(a, "touches"), strings(b, "touches"));
    if ta.is_empty() || tb.is_empty() {
        return true;
    }
    ta.iter().filter(|p| !INDEX_FILES.contains(p)).any(|p| {
        tb.iter()
            .any(|q| p == q || p.starts_with(&format!("{q}/")) || q.starts_with(&format!("{p}/")))
    })
}

fn frontier(tickets: &Map<String, Value>, limit: Option<usize>) -> (Vec<String>, BTreeSet<String>) {
    let stuck = blocked_by_dependency(tickets);
    let mut taken: Vec<&Value> = tickets
        .values()
        .filter(|t| ACTIVE.contains(&status(t)))
        .collect();
    let mut chosen = Vec::new();
    for (id, ticket) in tickets {
        if limit.is_some_and(|n| chosen.len() >= n) {
            break;
        }
        if status(ticket) != "pending" || stuck.contains(id) {
            continue;
        }
        if strings(ticket, "blockedBy")
            .iter()
            .any(|b| tickets.get(*b).is_none_or(|t| status(t) != "merged"))
        {
            continue;
        }
        if taken.iter().any(|other| overlaps(ticket, other)) {
            continue;
        }
        taken.push(ticket);
        chosen.push(id.clone());
    }
    (chosen, stuck)
}

pub fn stage_a_over(tickets: &Map<String, Value>) -> bool {
    let stuck = blocked_by_dependency(tickets);
    tickets
        .iter()
        .all(|(id, t)| ["merged", "blocked"].contains(&status(t)) || stuck.contains(id))
}

pub fn next_step(state: &Value, after: &str) -> Option<&'static str> {
    let left = STEPS.iter().skip_while(|(k, _)| *k != after).skip(1);
    left.map(|(k, _)| *k)
        .find(|k| state["steps"][*k]["state"].as_str().unwrap_or("pending") == "pending")
}

pub fn refusal(state: &Value, id: &str, implementers: usize) -> Option<String> {
    let all = tickets(state);
    let now = all.get(id).map_or("missing", status);
    if now != "pending" {
        return Some(format!("ticket {id} is {now}, not pending"));
    }
    let why = if free_slots(&all, implementers) == 0 {
        "implementer limit reached"
    } else if frontier(&all, None).0.iter().any(|t| t == id) {
        return None;
    } else {
        "a blocker isn't merged or its areas overlap a running ticket"
    };
    Some(format!("ticket {id} can't start yet: {why}"))
}

pub enum Next {
    Start(String),
    Fix(String),
    Merge(String),
    ResolveConflict(String),
    Wait(String),
    Step(&'static str),
}

pub fn next_actions(state: &Value, implementers: usize) -> Vec<Next> {
    let all = tickets(state);
    let (chosen, _) = frontier(&all, Some(free_slots(&all, implementers)));
    let step = next_step(state, "explore").filter(|_| chosen.is_empty() && stage_a_over(&all));
    let active = all.iter().filter_map(|(id, t)| {
        let action = match status(t) {
            _ if t.get("merging").is_some() => Next::Merge,
            "issues" => Next::Fix,
            "pass" => Next::Merge,
            "conflict" => Next::ResolveConflict,
            "running" => Next::Wait,
            _ => return None,
        };
        Some(action(id.clone()))
    });
    let starts = chosen.into_iter().map(Next::Start);
    starts.chain(active).chain(step.map(Next::Step)).collect()
}

pub fn is_finished(state: &Value) -> bool {
    next_actions(state, usize::MAX).is_empty()
}

pub fn brief_next(spec: &str, state: &Value) -> String {
    brief(spec, next_step(state, "explore").unwrap_or("retro"))
}

pub fn brief(spec: &str, step: &str) -> String {
    let label = STEPS
        .iter()
        .find(|(k, _)| *k == step)
        .map_or("", |(_, l)| *l);
    format!(
        "Continue implement-spec for run {spec} at {step} (step {label}). Run `python3 {} join {spec}`, then `~/.jig/bin/jig status {spec} --spec`, and follow it.",
        crate::repo::script("implement-spec", "drive.py")
    )
}

fn free_slots(tickets: &Map<String, Value>, implementers: usize) -> usize {
    implementers.saturating_sub(
        tickets
            .values()
            .filter(|t| WORKING.contains(&status(t)))
            .count(),
    )
}

fn active_line(spec: &str, state: &Value, next: &Next) -> Option<String> {
    let ticket = |id: &String| &state["tickets"][id];
    match next {
        Next::Fix(id) => {
            let fixes = ticket(id)["fixes"].as_u64().unwrap_or(0);
            Some(format!(
                "fix agent needed: {id} ({fixes} of {MAX_FIXES} fixes used), worktree {}\n",
                py(&ticket(id)["worktree"])
            ))
        }
        Next::Merge(id) => Some(format!(
            "ready to merge: {id}  (`~/.jig/bin/jig merge {spec} {id}`)\n"
        )),
        Next::ResolveConflict(id) => Some(format!(
            "merger needed: {id} conflicts with the integration branch; resolve it in {} by merging {} into {}, then merge again\n",
            py(&ticket(id)["worktree"]),
            py(&state["branch"]),
            py(&ticket(id)["branch"])
        )),
        Next::Wait(id) => Some(format!("running: {id}\n")),
        Next::Start(_) | Next::Step(_) => None,
    }
}

fn stage_a_over_lines(
    spec: &str,
    state: &Value,
    all: &Map<String, Value>,
    stuck: &BTreeSet<String>,
) -> String {
    let blocked: Vec<String> = all
        .iter()
        .filter(|(_, t)| status(t) == "blocked")
        .map(|(id, _)| id.clone())
        .chain(stuck.iter().cloned())
        .collect();
    let tail = if blocked.is_empty() {
        String::new()
    } else {
        format!(" or blocked ({})", blocked.join(", "))
    };
    format!(
        "stage A over: every ticket is merged{tail}.\nStart a fresh session for stage B with this brief:\n  {}\n",
        brief(spec, next_step(state, "tickets").unwrap_or("retro"))
    )
}

pub fn next_output(spec: &str, state: &Value, implementers: usize) -> String {
    let all = tickets(state);
    let stuck = blocked_by_dependency(&all);
    let actions = next_actions(state, implementers);
    let mut out = String::new();
    for next in &actions {
        if let Next::Start(id) = next {
            let _ = writeln!(
                out,
                "start {id}: {}  (`~/.jig/bin/jig claim {spec} {id}`)",
                py(&all[id]["title"])
            );
        }
    }
    for id in &stuck {
        let _ = writeln!(out, "blocked by a blocked ticket: {id}");
    }
    out.extend(actions.iter().filter_map(|n| active_line(spec, state, n)));
    if stage_a_over(&all) {
        out += &stage_a_over_lines(spec, state, &all, &stuck);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn t(status: &str, blocked_by: &[&str], touches: &[&str]) -> Value {
        json!({"title": "T", "status": status, "blockedBy": blocked_by, "touches": touches, "fixes": 1,
               "worktree": "/w", "branch": "b"})
    }

    fn all(list: Vec<(&str, Value)>) -> Map<String, Value> {
        list.into_iter().map(|(k, v)| (k.to_string(), v)).collect()
    }

    #[test]
    fn a_ticket_behind_a_blocked_one_is_stuck_transitively() {
        let tickets = all(vec![
            ("1", t("blocked", &[], &["a"])),
            ("2", t("pending", &["1"], &["b"])),
            ("3", t("pending", &["2"], &["c"])),
            ("4", t("pending", &[], &["d"])),
        ]);
        let stuck: Vec<String> = blocked_by_dependency(&tickets).into_iter().collect();
        assert_eq!(stuck, ["2", "3"]);
    }

    #[test]
    fn tickets_with_nested_or_no_paths_overlap_but_index_files_do_not() {
        assert!(overlaps(
            &t("pending", &[], &["src/a"]),
            &t("pending", &[], &["src/a/x.py"])
        ));
        assert!(overlaps(
            &t("pending", &[], &[]),
            &t("pending", &[], &["z"])
        ));
        assert!(!overlaps(
            &t("pending", &[], &["README.md"]),
            &t("pending", &[], &["README.md"])
        ));
        assert!(!overlaps(
            &t("pending", &[], &["src/ab"]),
            &t("pending", &[], &["src/a"])
        ));
    }

    #[test]
    fn the_frontier_skips_unmerged_blockers_and_overlaps_and_stops_at_the_limit() {
        let tickets = all(vec![
            ("1", t("merged", &[], &["a"])),
            ("2", t("pending", &["1"], &["b"])),
            ("3", t("pending", &[], &["b/x"])),
            ("4", t("pending", &["2"], &["c"])),
            ("5", t("pending", &[], &["d"])),
            ("6", t("pending", &[], &["e"])),
        ]);
        assert_eq!(frontier(&tickets, Some(2)).0, ["2", "5"]);
        assert_eq!(frontier(&tickets, None).0, ["2", "5", "6"]);
    }

    #[test]
    fn every_case_the_python_scheduler_is_tested_on_gives_the_same_tickets() {
        let cases: Value =
            serde_json::from_str(include_str!("../../tests/fixtures/schedule/cases.json")).unwrap();
        for case in cases.as_array().unwrap() {
            let (name, tickets) = (&case["name"], tickets(case));
            let implementers = case["implementers"].as_u64().unwrap().try_into().unwrap();
            let slots = free_slots(&tickets, implementers);
            let (start, stuck) = frontier(&tickets, Some(slots));
            assert_eq!(json!(start), case["start"], "{name}");
            assert_eq!(json!(stuck), case["stuck"], "{name}");
            for id in tickets.keys() {
                let refused = refusal(case, id, implementers).is_some();
                assert_eq!(refused, case["refused"].get(id).is_some(), "{name}: {id}");
            }
        }
    }

    #[test]
    fn running_work_holds_its_paths_and_its_slot() {
        let tickets = all(vec![
            ("1", t("running", &[], &["a"])),
            ("2", t("pending", &[], &["a/b"])),
        ]);
        assert_eq!(free_slots(&tickets, 1), 0);
        assert_eq!(frontier(&tickets, Some(1)).0, Vec::<String>::new());
    }

    #[test]
    fn next_prints_starts_then_stuck_then_each_ticket_state() {
        let state = json!({"branch": "int", "steps": {}, "tickets": all(vec![
            ("1", t("pass", &[], &["a"])),
            ("2", t("conflict", &[], &["b"])),
            ("3", t("pending", &[], &["c"])),
        ])});
        let text = next_output("s", &state, 4);
        assert_eq!(
            text,
            "start 3: T  (`~/.jig/bin/jig claim s 3`)\nready to merge: 1  (`~/.jig/bin/jig merge s 1`)\nmerger needed: 2 conflicts with the integration branch; resolve it in /w by merging int into b, then merge again\n"
        );
    }

    #[test]
    fn when_nothing_is_left_next_prints_the_stage_b_brief() {
        let state = json!({"steps": {"explore": {"state": "skipped"}, "tickets": {"state": "done"}},
                           "tickets": all(vec![("1", t("merged", &[], &[]))])});
        let text = next_output("s", &state, 1);
        assert!(text.starts_with("stage A over: every ticket is merged.\n"));
        assert!(text.contains("at review (step 7: review-change, triage and fixes)"));
    }

    #[test]
    fn the_stage_a_tail_names_blocked_and_stuck_tickets() {
        let state = json!({"steps": {}, "tickets": all(vec![
            ("1", t("blocked", &[], &[])),
            ("2", t("pending", &["1"], &[])),
            ("3", t("merged", &[], &[])),
        ])});
        let text = next_output("s", &state, 1);
        assert!(text.contains("stage A over: every ticket is merged or blocked (1, 2).\n"));
    }

    #[test]
    fn once_review_is_done_the_stage_b_brief_names_e2e() {
        let state = json!({"steps": {"explore": {"state": "skipped"}, "tickets": {"state": "done"},
                                     "review": {"state": "done"}},
                           "tickets": all(vec![("1", t("merged", &[], &[]))])});
        let text = next_output("s", &state, 1);
        assert!(
            text.contains("at e2e (step 7: the full end-to-end suite on the integration branch)")
        );
    }
}
