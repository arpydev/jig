use super::log::Figures;
use super::*;
use crate::launch::Action;
use crate::repo::testing::scratch;
use serde_json::json;
use std::fs;
use std::io::Write as _;
use std::os::unix::fs::PermissionsExt as _;

fn event(id: &str, body: Body) -> Event {
    let (id, time) = (id.to_string(), "2026-12-27T10:00:00Z".to_string());
    let facts = serde_json::Map::new();
    Event {
        id,
        time,
        body,
        facts,
    }
}

fn result(id: &str, text: &str) -> Event {
    let (call, text) = (id.to_string(), text.to_string());
    event(
        id,
        Body::Result {
            call,
            failed: false,
            text,
            line: None,
        },
    )
}

fn saved(events: &[Event]) -> Vec<serde_json::Value> {
    let log = Log::open(&scratch("events"), "7");
    log.append("s1", None, events, 1).unwrap();
    log.events().unwrap()
}

#[test]
fn an_event_is_saved_in_the_shared_shape_under_its_session_and_parent() {
    let log = Log::open(&scratch("events"), "7");
    let failed = Body::Result {
        call: "c1".to_string(),
        failed: true,
        text: "no".to_string(),
        line: None,
    };
    log.append("child", Some("s1"), &[event("e1", failed)], 9)
        .unwrap();
    let expected = json!({"version": 1, "id": "e1", "time": "2026-12-27T10:00:00Z", "run": "7",
        "session": "child", "parentSession": "s1", "event": "result", "call": "c1",
        "failed": true, "text": "no", "shortened": false, "length": 2});
    assert_eq!(log.events().unwrap(), [expected]);
    assert_eq!(log.position("child"), 9);
    assert_eq!(log.position("unread"), 0);
}

#[test]
fn an_action_names_its_call_its_kind_and_its_detail() {
    let action = Body::Action {
        call: "c1".to_string(),
        kind: Action::Command,
        detail: "ls".to_string(),
        change: None,
    };
    let row = &saved(&[event("e1", action)])[0];
    assert_eq!(
        (&row["event"], &row["call"], &row["kind"], &row["detail"]),
        (
            &json!("action"),
            &json!("c1"),
            &json!("command"),
            &json!("ls")
        )
    );
}

#[test]
fn an_event_already_saved_for_the_run_is_not_saved_again_even_under_another_session() {
    let log = Log::open(&scratch("events"), "7");
    let first = [result("e1", "a"), result("e1", "a")];
    log.append("s1", None, &first, 1).unwrap();
    log.append("fork", None, &[result("e1", "a"), result("e2", "b")], 2)
        .unwrap();
    let rows = log.events().unwrap();
    let ids: Vec<_> = rows
        .iter()
        .map(|row| (row["session"].as_str(), row["id"].as_str()))
        .collect();
    assert_eq!(ids, [(Some("fork"), Some("e2")), (Some("s1"), Some("e1"))]);
}

#[test]
fn a_result_over_the_cap_keeps_its_start_and_end_and_says_so() {
    for (length, shortened) in [(15_999, false), (16_000, false), (16_001, true)] {
        let text = format!("S{}E", "é".repeat(length - 2));
        let row = &saved(&[result("e1", &text)])[0];
        let kept = row["text"].as_str().unwrap();
        assert_eq!(row["shortened"], shortened, "{length}");
        assert_eq!(row["length"], length);
        assert_eq!(kept.chars().count(), length.min(16_000));
        assert!(kept.starts_with('S') && kept.ends_with('E'));
    }
}

fn token() -> String {
    format!("ghp_{}", "a1B2".repeat(9))
}

#[test]
fn a_token_is_removed_from_a_message_a_command_and_a_result() {
    let said = format!("use {} now", token());
    let command = Body::Action {
        call: "c".to_string(),
        kind: Action::Command,
        detail: said.clone(),
        change: None,
    };
    let events = [
        event("e1", Body::Message(said.clone())),
        event("e2", command),
        result("e3", &said),
    ];
    let rows = saved(&events);
    assert_eq!(rows.len(), 3);
    for (row, key) in rows.iter().zip(["text", "detail", "text"]) {
        assert_eq!(row[key], "use [removed] now", "{key}");
    }
}

#[test]
fn each_recognised_form_of_secret_is_removed() {
    let forms = [
        ("npm_Zq9Zq9Zq9Zq9Zq9Zq9Zq9Zq9Zq9Zq9Zq9Zq9", "[removed]"),
        (concat!("sk_", "live_Zq9Zq9Zq9Zq9Zq9Zq9Zq9Zq9"), "[removed]"),
        (concat!("rk_", "test_Zq9Zq9Zq9Zq9Zq9Zq9Zq9Zq9"), "[removed]"),
        (
            "Authorization: token Zq9Zq9Zq9Zq9Zq9Zq9",
            "Authorization: token [removed]",
        ),
        (
            "\"authorization\": \"Basic dXNlcjpaUTlacTlacTk=\"",
            "\"authorization\": \"Basic [removed]\"",
        ),
        (
            "curl -s -u admin:Zq9Zq9 https://db.invalid",
            "curl -s -u admin:[removed] https://db.invalid",
        ),
        (
            "curl https://db.invalid \\\n  --user 'admin:Zq9 Zq9'",
            "curl https://db.invalid \\\n  --user 'admin:[removed]'",
        ),
        ("curl -u \"admin:$PASS\" x", "curl -u \"admin:$PASS\" x"),
        ("docker run -u 1000:1000 x", "docker run -u 1000:1000 x"),
        ("a basic understanding", "a basic understanding"),
    ];
    for (said, expected) in forms {
        let row = &saved(&[result("e1", said)])[0];
        assert_eq!(row["text"], expected, "{said}");
    }
}

#[test]
fn a_key_is_removed_at_the_start_of_a_word_and_words_holding_its_prefix_are_kept() {
    let forms = [
        (
            "src/task-runner-configuration-loader.py",
            "src/task-runner-configuration-loader.py",
        ),
        (
            "risk-assessment-of-the-release-plan",
            "risk-assessment-of-the-release-plan",
        ),
        (
            concat!("key=", "sk-", "Zq9Zq9Zq9Zq9Zq9Zq9Zq9Zq9"),
            "key=[removed]",
        ),
        (
            concat!("one\\n", "sk-", "Zq9Zq9Zq9Zq9Zq9Zq9Zq9Zq9"),
            "one\\n[removed]",
        ),
        (
            r#"{\"token\": \"abcdefgh12345\"}"#,
            r#"{\"token\": \"[removed]\"}"#,
        ),
        (
            "Authorization: Bearer abc123def456",
            "Authorization: Bearer [removed]",
        ),
        (
            "password=\"correct horse battery\"",
            "password=\"[removed]\"",
        ),
        (
            "AccountKey=abcdEFGH1234abcdEFGH1234==",
            "AccountKey=[removed]",
        ),
        ("glpat-abcdefghij1234567890", "[removed]"),
        (
            "password=\"$DB_PASSWORD here\"",
            "password=\"$DB_PASSWORD here\"",
        ),
    ];
    for (said, expected) in forms {
        let row = &saved(&[result("e1", said)])[0];
        assert_eq!(row["text"], expected, "{said}");
    }
}

#[test]
fn a_token_the_cut_would_split_leaves_no_part_behind() {
    for before in [7_980, 7_990, 8_010, 11_990] {
        let text = format!("{} {} {}", "x".repeat(before), token(), "y".repeat(12_000));
        let row = &saved(&[result("e1", &text)])[0];
        assert!(!row["text"].as_str().unwrap().contains("a1B2"), "{before}");
    }
}

#[test]
fn only_the_user_can_read_what_is_saved() {
    let runs = scratch("events");
    let log = Log::open(&runs, "7");
    log.append("s1", None, &[result("e1", "a")], 1).unwrap();
    let mode = |name: &str| {
        let found = fs::metadata(runs.join(name)).unwrap();
        found.permissions().mode() & 0o777
    };
    assert_eq!(mode("7-events"), 0o700);
    assert_eq!(mode("7-events/s1.jsonl"), 0o600);
    assert_eq!(mode("7-events/s1.position"), 0o600);
}

#[test]
fn a_line_cut_off_while_it_was_written_does_not_spoil_the_next_one() {
    let runs = scratch("events");
    let log = Log::open(&runs, "7");
    log.append("s1", None, &[result("e1", "a")], 1).unwrap();
    let file = runs.join("7-events/s1.jsonl");
    let mut file = fs::OpenOptions::new().append(true).open(file).unwrap();
    file.write_all(b"{\"id\":").unwrap();
    log.append("s1", None, &[result("e2", "b")], 2).unwrap();
    assert_eq!(log.events().unwrap().len(), 2);
}

#[test]
fn a_long_input_of_a_call_is_shortened_and_says_so_in_its_detail() {
    let action = |kind| Body::Action {
        call: "c".to_string(),
        kind,
        detail: "x".repeat(20_000),
        change: None,
    };
    let events = [
        event("e1", action(Action::Other)),
        event("e2", action(Action::Command)),
    ];
    let rows = saved(&events);
    let other = rows[0]["detail"].as_str().unwrap();
    assert!(other.len() < 16_100 && other.contains("[shortened]"));
    assert_eq!(rows[1]["detail"].as_str().unwrap().len(), 20_000);
}

#[test]
fn each_session_has_its_counts_and_the_share_of_result_text_kept() {
    let log = Log::open(&scratch("events"), "7");
    let gap = event("g", Body::Gap("a row can't be read".to_string()));
    let events = [result("e1", &"x".repeat(32_000)), result("e2", "ok"), gap];
    log.append("s1", None, &events, 1).unwrap();
    let expected = Figures {
        session: "s1".to_string(),
        events: 3,
        gaps: 1,
        shortened: 1,
        kept: 16_002,
        length: 32_002,
    };
    assert_eq!(log.figures().unwrap(), [expected]);
}
