use super::tests::{catch_up, each, projects, row, saved, subagent};
use crate::events::Log;
use crate::repo::testing::scratch;
use serde_json::{json, Value};

fn typed(uuid: &str, text: &str, origin: &str) -> Value {
    let mut row = row("user", uuid, &json!(text));
    row["origin"] = json!({"kind": origin});
    row
}

fn tool(uuid: &str, id: &str, name: &str, input: &Value) -> Value {
    let block = json!([{"type": "tool_use", "id": id, "name": name, "input": input}]);
    row("assistant", uuid, &block)
}

#[test]
fn each_message_says_who_wrote_it_when_the_transcript_does() {
    let mut brief = row("user", "u3", &json!("a launched brief"));
    brief["hostSaysNotTyped"] = json!(true);
    let mut proposed = typed("u4", "started for you", "human");
    proposed["hostSaysNotTyped"] = json!(true);
    let rows = saved(&projects(&[
        typed("u1", "from me", "human"),
        row("assistant", "u2", &json!("from the agent")),
        brief,
        proposed,
        row("user", "u5", &json!("no marks")),
    ]));
    let authors: Vec<Option<&str>> = rows.iter().map(|row| row["author"].as_str()).collect();
    assert_eq!(
        authors,
        [Some("developer"), Some("agent"), None, None, None]
    );
}

#[test]
fn a_message_another_session_sends_is_saved_as_its_own_and_task_notices_are_not() {
    let mut peer = typed("u1", "Another session sent: <wrapped>", "peer");
    peer["isMeta"] = json!(true);
    peer["origin"]["body"] = json!("the report");
    let rows = saved(&projects(&[
        peer,
        typed("u2", "a task finished", "task-notification"),
    ]));
    assert_eq!(each(&rows, "text"), ["the report"]);
    assert_eq!(each(&rows, "author"), ["session"]);
}

#[test]
fn a_subagents_brief_is_written_by_a_session_not_the_developer() {
    let projects = projects(&[]);
    let mut brief = row("user", "a1", &json!("check this"));
    brief["isSidechain"] = json!(true);
    subagent(&projects, "x", &json!({}), &[brief]);
    assert_eq!(each(&saved(&projects), "author"), ["session"]);
}

#[test]
fn an_event_says_its_model_and_folder_when_the_row_does() {
    let mut answer = row("assistant", "u1", &json!("done"));
    answer["message"]["model"] = json!("made-up-model");
    answer["cwd"] = json!("/work/made-up");
    let mut note = row("assistant", "u2", &json!("app error"));
    note["message"]["model"] = json!("<synthetic>");
    let rows = saved(&projects(&[answer, note]));
    assert_eq!(rows[0]["model"], "made-up-model");
    assert_eq!(rows[0]["folder"], "/work/made-up");
    assert_eq!(rows[1].get("model"), None);
    assert_eq!(rows[1].get("folder"), None);
}

#[test]
fn an_edit_saves_its_change_and_its_result_the_line() {
    let input = json!({"file_path": "a.rs", "old_string": "one",
        "new_string": "password = \"hunter2hunter2\""});
    let write = json!({"file_path": "b.rs", "content": "all new"});
    let done = json!([{"type": "tool_result", "tool_use_id": "c1", "content": "ok"}]);
    let mut result = row("user", "u3", &done);
    result["toolUseResult"] = json!({"structuredPatch": [{"oldStart": 7, "newStart": 9,
        "lines": [" kept", " kept", "-one", "+two", " kept"]}]});
    let unpatched = json!([{"type": "tool_result", "tool_use_id": "c2", "content": "ok"}]);
    let rows = saved(&projects(&[
        tool("u1", "c1", "Edit", &input),
        tool("u2", "c2", "Write", &write),
        result,
        row("user", "u4", &unpatched),
    ]));
    let changed = json!({"old": "one", "new": "password = \"[removed]\""});
    assert_eq!(rows[0]["change"], changed);
    assert_eq!(rows[1]["change"], json!({"old": "", "new": "all new"}));
    assert_eq!(rows[2]["line"], 11);
    assert_eq!(rows[3].get("line"), None);
}

#[test]
fn a_long_change_keeps_16000_characters_across_both_sides() {
    let input = json!({"file_path": "a", "old_string": "q".repeat(100),
        "new_string": "z".repeat(20_000)});
    let rows = saved(&projects(&[tool("u1", "c1", "Edit", &input)]));
    let kept = |side: &str, of: char| {
        let text = rows[0]["change"][side].as_str().unwrap();
        text.matches(of).count()
    };
    assert_eq!((kept("old", 'q'), kept("new", 'z')), (100, 15_900));
    let new = rows[0]["change"]["new"].as_str().unwrap();
    assert!(new.contains("[shortened]"));
}

#[test]
fn a_question_to_the_developer_is_its_own_kind_of_action() {
    let input = json!({"questions": [{"question": "Which one?"}, {"question": "When?"}]});
    let rows = saved(&projects(&[tool("u1", "c1", "AskUserQuestion", &input)]));
    assert_eq!(rows[0]["kind"], "question");
    assert_eq!(rows[0]["detail"], "Which one?\nWhen?");
}

#[test]
fn a_pasted_image_says_it_was_not_saved() {
    let pasted = json!([
        {"type": "image", "source": {"type": "base64", "data": "aGVsbG8="}},
        {"type": "text", "text": "what is this?"},
    ]);
    let rows = saved(&projects(&[row("user", "u1", &pasted)]));
    assert_eq!(each(&rows, "text"), ["[image not saved]", "what is this?"]);
}

#[test]
fn a_launched_session_names_the_session_that_started_it() {
    let derived = json!({"type": "derived-from", "sessionId": "s1", "sessions": [
        {"id": null, "via": "launch", "started": "s1"},
        {"id": "other", "via": "fork", "started": "s1"},
        {"id": "parent", "via": "launch", "started": "s1"},
        {"id": "above", "via": "launch", "started": "parent"},
    ]});
    let projects = projects(&[derived.clone(), row("user", "u1", &json!("go")), derived]);
    let log = Log::open(&scratch("events"), "7");
    let rows = catch_up(&projects, &log, "s1");
    assert_eq!(each(&rows, "event"), ["started", "message"]);
    assert_eq!(rows[0]["by"], "parent");
}

#[test]
fn a_starter_read_after_a_session_finished_leaves_it_finished() {
    let mut ended = row(
        "assistant",
        "u1",
        &json!([{"type": "text", "text": "done"}]),
    );
    ended["message"]["stop_reason"] = json!("end_turn");
    let derived = json!({"type": "derived-from", "sessionId": "s1",
        "sessions": [{"id": "parent", "via": "launch", "started": "s1"}]});
    let log = Log::open(&scratch("events"), "7");
    catch_up(&projects(&[ended, derived]), &log, "s1");
    assert!(log.members().unwrap()[0].ended);
}

#[test]
fn a_message_another_session_sends_mid_turn_is_saved() {
    let sent = json!({"type": "attachment", "uuid": "u1", "timestamp": "2026-12-28T10:00:00Z",
        "attachment": {"type": "queued_command", "commandMode": "prompt", "isMeta": true,
            "prompt": "Another session sent: <wrapped>",
            "origin": {"kind": "peer", "body": "the report"}}});
    let rows = saved(&projects(&[sent]));
    assert_eq!(each(&rows, "text"), ["the report"]);
    assert_eq!(each(&rows, "author"), ["session"]);
}

#[test]
fn a_question_the_developer_has_since_written_past_is_no_longer_waiting() {
    let input = json!({"questions": [{"question": "Which one?"}]});
    let asked = tool("u1", "c1", "AskUserQuestion", &input);
    let log = Log::open(&scratch("events"), "7");
    catch_up(&projects(std::slice::from_ref(&asked)), &log, "s1");
    assert!(log.members().unwrap()[0].asking);
    let log = Log::open(&scratch("events"), "7");
    let after = typed("u2", "never mind, do this", "human");
    catch_up(&projects(&[asked, after]), &log, "s1");
    assert!(!log.members().unwrap()[0].asking);
}
