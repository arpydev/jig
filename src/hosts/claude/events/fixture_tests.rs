use super::tests::{catch_up, each};
use crate::events::Log;
use crate::repo::testing::scratch;
use serde_json::Value;
use std::path::Path;

fn recorded(log: &Log, session: &str) -> Vec<Value> {
    let projects = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/transcripts");
    catch_up(&projects, log, session)
}

fn of<'a>(rows: &'a [Value], session: &str) -> Vec<&'a Value> {
    rows.iter()
        .filter(|row| row["session"] == session)
        .collect()
}

#[test]
fn a_recorded_transcript_keeps_what_was_said_and_what_each_call_did() {
    let rows = recorded(&Log::open(&scratch("events"), "7"), "s1");
    let main: Vec<Value> = of(&rows, "s1").into_iter().cloned().collect();
    assert_eq!(
        each(&main, "event").join(" "),
        "message action result message action action result gap gap"
    );
    let said =
        "please fix <pasted_content id=\"a1\">a made-up log</pasted_content id=\"a1\"> thanks";
    assert_eq!(main[0]["text"], said);
    assert_eq!(
        main[1]["detail"],
        r#"Grep {"pattern":"made_up","path":"src"}"#
    );
    let output = "before\ngrep: \"<system-reminder>\" is literal\nTAIL";
    assert_eq!(main[2]["text"], output);
    assert_eq!(main[3]["text"], "stop, use the other branch");
    assert_eq!(main[6]["failed"], true);
    assert_eq!(of(&rows, "agent-x")[0]["parentSession"], "s1");
}

#[test]
fn a_recorded_fork_adds_only_its_own_rows() {
    let log = Log::open(&scratch("events"), "7");
    recorded(&log, "s1");
    let rows = recorded(&log, "s2");
    let forked: Vec<&Value> = of(&rows, "s2");
    assert_eq!(forked.len(), 1);
    assert_eq!(forked[0]["text"], "carry on in the fork");
}
