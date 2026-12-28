use super::read;
use crate::events::Log;
use crate::repo::testing::scratch;
use serde_json::{json, Value};
use std::fs;
use std::io::Write as _;
use std::path::{Path, PathBuf};

pub(super) fn row(kind: &str, uuid: &str, content: &Value) -> Value {
    json!({"type": kind, "uuid": uuid, "timestamp": "2026-12-27T10:00:00Z",
        "message": {"id": format!("m-{uuid}"), "content": content}})
}

fn call(uuid: &str, id: &str) -> Value {
    let input = json!({"command": "ls made-up"});
    let block = json!([{"type": "tool_use", "id": id, "name": "Bash", "input": input}]);
    row("assistant", uuid, &block)
}

fn write(path: &Path, rows: &[Value]) {
    fs::create_dir_all(path.parent().unwrap()).unwrap();
    let text: String = rows.iter().map(|row| row.to_string() + "\n").collect();
    fs::write(path, text).unwrap();
}

pub(super) fn projects(rows: &[Value]) -> PathBuf {
    let projects = scratch("transcripts");
    write(&projects.join("p/s1.jsonl"), rows);
    projects
}

pub(super) fn subagent(projects: &Path, id: &str, meta: &Value, rows: &[Value]) {
    let folder = projects.join("p/s1/subagents");
    write(&folder.join(format!("agent-{id}.jsonl")), rows);
    fs::write(
        folder.join(format!("agent-{id}.meta.json")),
        meta.to_string(),
    )
    .unwrap();
}

pub(super) fn catch_up(projects: &Path, log: &Log, session: &str) -> Vec<Value> {
    for batch in read(projects, session, &|name| log.position(name)) {
        let parent = batch.parent.as_deref();
        log.append(&batch.session, parent, &batch.events, batch.position)
            .unwrap();
    }
    log.events().unwrap()
}

pub(super) fn saved(projects: &Path) -> Vec<Value> {
    catch_up(projects, &Log::open(&scratch("events"), "7"), "s1")
}

pub(super) fn each<'a>(rows: &'a [Value], key: &str) -> Vec<&'a str> {
    rows.iter().filter_map(|row| row[key].as_str()).collect()
}

#[test]
fn a_failed_tool_call_is_saved_with_a_result_that_names_it() {
    let failed = json!([{"type": "tool_result", "tool_use_id": "c1", "is_error": true,
        "content": [{"type": "text", "text": "no such file"}]}]);
    let rows = saved(&projects(&[call("u1", "c1"), row("user", "u2", &failed)]));
    assert_eq!(each(&rows, "event"), ["action", "result"]);
    assert_eq!(each(&rows, "call"), ["c1", "c1"]);
    assert_eq!(rows[0]["kind"], "command");
    assert_eq!(rows[0]["detail"], "ls made-up");
    assert_eq!(rows[1]["failed"], true);
    assert_eq!(rows[1]["text"], "no such file");
}

#[test]
fn thinking_reminders_and_the_apps_own_rows_are_left_out() {
    let asked = json!("<system-reminder>app text</system-reminder>make a thing");
    let mut meta = row("user", "u0", &json!("app note"));
    meta["isMeta"] = json!(true);
    let answer = json!([{"type": "thinking", "thinking": "private"},
        {"type": "text", "text": "done"}]);
    let mut ended = row("assistant", "u2", &answer);
    ended["message"]["stop_reason"] = json!("end_turn");
    let rows = saved(&projects(&[
        meta,
        json!({"type": "file-history-snapshot"}),
        row("user", "u1", &asked),
        ended,
    ]));
    assert_eq!(each(&rows, "event"), ["message", "message", "finished"]);
    assert_eq!(each(&rows, "text"), ["make a thing", "done"]);
}

#[test]
fn a_subagent_is_finished_once_its_report_is_delivered_and_works_again_when_resumed() {
    let report = json!([{"type": "tool_use", "id": "c2", "name": "SubagentHandback",
        "input": {"message": "all done"}}]);
    let answer =
        |call: &str| json!([{"type": "tool_result", "tool_use_id": call, "content": "ok"}]);
    let mut delivered = row("user", "a4", &answer("c2"));
    delivered["toolEndsTurn"] = json!(true);
    let mut rows = vec![
        call("a1", "c1"),
        row("user", "a2", &answer("c1")),
        row("assistant", "a3", &report),
        delivered,
    ];
    let projects = projects(&[call("u1", "t1")]);
    let log = Log::open(&scratch("events"), "7");
    let meta = json!({"toolUseId": "t1", "spawnDepth": 1});
    let mut ended = || {
        subagent(&projects, "x", &meta, &rows);
        catch_up(&projects, &log, "s1");
        rows.push(row("user", "a5", &json!("one more thing")));
        let members = log.members().unwrap();
        members
            .iter()
            .find(|m| m.session == "agent-x")
            .unwrap()
            .ended
    };
    assert!(ended());
    assert!(!ended());
    let saved = log.of_session("agent-x").unwrap().unwrap();
    assert_eq!(
        each(&saved, "event"),
        ["action", "result", "action", "result", "finished", "message"]
    );
}

#[test]
fn an_error_from_the_service_is_saved_as_failed() {
    let mut error = row(
        "assistant",
        "u1",
        &json!([{"type": "text", "text": "overloaded"}]),
    );
    error["isApiErrorMessage"] = json!(true);
    let rows = saved(&projects(&[error]));
    assert_eq!(each(&rows, "event"), ["failed"]);
    assert_eq!(each(&rows, "reason"), ["overloaded"]);
}

#[test]
fn two_subagents_are_saved_under_their_own_sessions_linked_to_their_starter() {
    let projects = projects(&[call("u1", "t1"), call("u2", "t2")]);
    let meta = |tool: &str, depth: u8| json!({"toolUseId": tool, "spawnDepth": depth});
    let mut side = call("a1", "t3");
    side["isSidechain"] = json!(true);
    subagent(&projects, "x", &meta("t1", 1), &[side]);
    subagent(&projects, "y", &meta("t2", 1), &[call("b1", "c2")]);
    subagent(&projects, "z", &meta("t3", 2), &[call("c1", "c3")]);
    let rows = saved(&projects);
    let linked = |session: &str| {
        let row = rows.iter().find(|row| row["session"] == session).unwrap();
        row["parentSession"].clone()
    };
    assert_eq!(linked("s1"), Value::Null);
    assert_eq!(linked("agent-x"), "s1");
    assert_eq!(linked("agent-y"), "s1");
    assert_eq!(linked("agent-z"), "agent-x");
}

#[test]
fn a_second_read_takes_only_what_was_added_and_waits_for_a_whole_row() {
    let projects = projects(&[call("u1", "c1")]);
    let file = projects.join("p/s1.jsonl");
    let next = call("u2", "c2").to_string();
    let (start, end) = next.split_at(20);
    let mut transcript = fs::OpenOptions::new().append(true).open(file).unwrap();
    transcript.write_all(start.as_bytes()).unwrap();
    let log = Log::open(&scratch("events"), "7");
    assert_eq!(each(&catch_up(&projects, &log, "s1"), "call"), ["c1"]);
    writeln!(transcript, "{end}").unwrap();
    assert_eq!(each(&catch_up(&projects, &log, "s1"), "call"), ["c1", "c2"]);
    assert_eq!(catch_up(&projects, &log, "s1").len(), 2);
}

#[test]
fn a_fork_that_repeats_its_rows_saves_them_once() {
    let projects = projects(&[call("u1", "c1")]);
    write(
        &projects.join("p/s2.jsonl"),
        &[call("u1", "c1"), call("u2", "c2")],
    );
    let log = Log::open(&scratch("events"), "7");
    catch_up(&projects, &log, "s1");
    assert_eq!(each(&catch_up(&projects, &log, "s2"), "call"), ["c1", "c2"]);
}

#[test]
fn a_missing_transcript_is_one_gap() {
    let log = Log::open(&scratch("events"), "7");
    let projects = scratch("transcripts");
    catch_up(&projects, &log, "gone");
    let rows = catch_up(&projects, &log, "gone");
    assert_eq!(each(&rows, "event"), ["gap"]);
    assert_eq!(each(&rows, "reason"), ["no transcript"]);
}

#[test]
fn a_row_or_block_that_cannot_be_read_is_a_gap_between_the_good_ones() {
    let projects = projects(&[]);
    let odd = row("assistant", "u2", &json!([{"type": "hologram"}]));
    let empty = json!({"type": "user", "uuid": "u3"});
    let text = format!(
        "{}\nnot json\n{odd}\n{empty}\n{}\n",
        call("u1", "c1"),
        call("u4", "c4")
    );
    fs::write(projects.join("p/s1.jsonl"), text).unwrap();
    let rows = saved(&projects);
    assert_eq!(
        each(&rows, "event"),
        ["action", "gap", "gap", "gap", "action"]
    );
    assert!(rows.iter().all(|row| row["time"] != ""));
}

#[test]
fn a_transcript_that_got_shorter_is_read_again_from_the_start() {
    let projects = projects(&[call("u1", "c1"), call("u2", "c2")]);
    let log = Log::open(&scratch("events"), "7");
    catch_up(&projects, &log, "s1");
    write(&projects.join("p/s1.jsonl"), &[call("u3", "c3")]);
    let rows = catch_up(&projects, &log, "s1");
    assert_eq!(each(&rows, "call"), ["c1", "c2", "c3"]);
}

#[test]
fn of_several_copies_of_a_transcript_the_largest_is_read() {
    let projects = projects(&[call("u1", "c1")]);
    write(
        &projects.join("q/s1.jsonl"),
        &[call("u1", "c1"), call("u2", "c2")],
    );
    assert_eq!(each(&saved(&projects), "call"), ["c1", "c2"]);
}

#[test]
fn a_side_row_is_not_part_of_the_main_session() {
    let mut side = call("u1", "c1");
    side["isSidechain"] = json!(true);
    let rows = saved(&projects(&[side, call("u2", "c2")]));
    assert_eq!(each(&rows, "call"), ["c2"]);
}

#[test]
fn a_message_split_over_rows_finishes_once() {
    let ended = |uuid: &str| {
        let text = json!([{"type": "text", "text": "done"}]);
        let mut row = row("assistant", uuid, &text);
        row["message"] = json!({"id": "m", "stop_reason": "end_turn", "content": text});
        row
    };
    let rows = saved(&projects(&[ended("u1"), ended("u2")]));
    assert_eq!(each(&rows, "event"), ["message", "finished", "message"]);
}

#[test]
fn a_nested_subagent_finds_its_starter_however_the_row_is_spaced() {
    let projects = projects(&[call("u1", "t1")]);
    let folder = projects.join("p/s1/subagents");
    let meta = |tool: &str, depth: u8| json!({"toolUseId": tool, "spawnDepth": depth});
    subagent(&projects, "x", &meta("t1", 1), &[]);
    let spaced = call("a1", "t3").to_string().replace("\"id\":", "\"id\": ");
    fs::write(folder.join("agent-x.jsonl"), spaced + "\n").unwrap();
    subagent(&projects, "z", &meta("t3", 2), &[call("c1", "c3")]);
    let rows = saved(&projects);
    let nested = rows.iter().find(|row| row["session"] == "agent-z");
    assert_eq!(nested.unwrap()["parentSession"], "agent-x");
}

#[test]
fn a_transcript_removed_after_it_was_copied_is_not_a_gap() {
    let projects = projects(&[call("u1", "c1")]);
    let log = Log::open(&scratch("events"), "7");
    catch_up(&projects, &log, "s1");
    fs::remove_file(projects.join("p/s1.jsonl")).unwrap();
    assert_eq!(each(&catch_up(&projects, &log, "s1"), "event"), ["action"]);
}
