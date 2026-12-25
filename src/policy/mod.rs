mod alone;

use crate::repo::Settings;
pub use alone::asked_about;
use alone::{carries_on, words};
use serde_json::{json, Map, Value};
use std::fs;
use std::path::Path;

fn runs_with_state(runs: &Path) -> Vec<(String, Value)> {
    let Ok(entries) = fs::read_dir(runs) else {
        return Vec::new();
    };
    let mut found: Vec<(String, Value)> = entries
        .filter_map(Result::ok)
        .filter_map(|e| {
            let name = e.file_name().to_string_lossy().into_owned();
            let ticket = name.strip_suffix("-implement.json")?.to_string();
            let state = serde_json::from_str(&fs::read_to_string(e.path()).ok()?).ok()?;
            Some((ticket, state))
        })
        .collect();
    found.sort_by(|a, b| a.0.cmp(&b.0));
    found
}

fn lists(state: &Value, key: &str, session: &str) -> bool {
    state
        .get(key)
        .and_then(Value::as_array)
        .is_some_and(|a| a.iter().any(|s| s == session))
}

pub fn stage_over(state: &Value, session: &str) -> bool {
    lists(state, "ended_sessions", session) && !lists(state, "stay", session)
}

fn cwd_of<'a>(event: &'a Value, fallback: &'a Path) -> &'a Path {
    event
        .get("cwd")
        .and_then(Value::as_str)
        .map_or(fallback, Path::new)
}

fn deny_reason(event: &Value, settings: &Settings) -> Option<String> {
    let session = event
        .get("session_id")
        .and_then(Value::as_str)
        .filter(|s| !s.is_empty())?;
    let runs = settings.runs().ok()?;
    if !runs.is_dir() {
        return None;
    }
    let (ticket, state) = runs_with_state(&runs)
        .into_iter()
        .find(|(_, state)| stage_over(state, session))?;
    let command = event["tool_input"]
        .get("command")
        .and_then(Value::as_str)
        .unwrap_or("");
    let carries_on = || words(command).is_some_and(|words| carries_on(&words));
    let runs_the_handover = event["tool_name"] == "Bash"
        && (command.contains("implement/scripts/stage.py") || carries_on());
    if runs_the_handover || event["tool_name"] == "mcp__ccd_turn__wrap_up" {
        return None;
    }
    let phase = state
        .get("phase")
        .map_or_else(|| "None".to_string(), crate::schedule::py);
    let handoff = runs.join(format!("{ticket}-handoff.md"));
    Some(format!(
        "stage-guard: this session's stage is over ({ticket} moves to the {phase} phase in a fresh session). Only the handoff is left: write {}, run `~/.jig/bin/jig advance {ticket} --check`, then offer the fresh session with the brief it prints. `jig implement {ticket}` carries the run on from here; it, `jig advance`, `git push` and `gh pr create` are allowed too, each as a command on its own with those words unquoted. If the developer says to stay in this session, run `stage.py stay {ticket}`; never run it on your own.",
        handoff.display()
    ))
}

pub fn decision(event: &Value, cwd_fallback: &Path) -> String {
    let Ok(Some((settings, warning))) = Settings::for_guard(cwd_of(event, cwd_fallback)) else {
        return String::new();
    };
    let mut answer = Map::new();
    if let Some(warning) = warning {
        answer.insert("systemMessage".into(), warning.into());
    }
    if let Some(reason) = deny_reason(event, &settings) {
        answer.insert(
            "hookSpecificOutput".into(),
            json!({"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}),
        );
    }
    if answer.is_empty() {
        return String::new();
    }
    Value::Object(answer).to_string()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::repo::testing::scratch;
    use std::path::PathBuf;

    fn repo(implement: &str) -> PathBuf {
        let root = scratch("pre");
        fs::create_dir_all(root.join(".git")).unwrap();
        fs::create_dir_all(root.join(".claude/wr/runs")).unwrap();
        fs::write(
            root.join(".claude/workflow.json"),
            r#"{"runData": ".claude/wr"}"#,
        )
        .unwrap();
        fs::write(root.join(".claude/wr/runs/72-implement.json"), implement).unwrap();
        root
    }

    fn bash(root: &Path, command: &str) -> Value {
        json!({"session_id": "s1", "cwd": root, "tool_name": "Bash", "tool_input": {"command": command}})
    }

    #[test]
    fn a_session_whose_stage_is_not_over_is_allowed_silently() {
        let root = repo(r#"{"sessions": ["s1"], "ended_sessions": [], "phase": "build"}"#);
        assert_eq!(decision(&bash(&root, "ls"), &root), "");
    }

    #[test]
    fn a_session_whose_stage_is_over_is_denied_with_the_stage_over_rule() {
        let root = repo(r#"{"sessions": ["s1"], "ended_sessions": ["s1"], "phase": "verify"}"#);
        let out: Value = serde_json::from_str(&decision(&bash(&root, "ls"), &root)).unwrap();
        let reason = out["hookSpecificOutput"]["permissionDecisionReason"]
            .as_str()
            .unwrap();
        assert_eq!(out["hookSpecificOutput"]["permissionDecision"], "deny");
        assert!(reason.starts_with(
            "stage-guard: this session's stage is over (72 moves to the verify phase"
        ));
    }

    #[test]
    fn running_stage_py_is_allowed_after_the_stage_is_over() {
        let root = repo(r#"{"sessions": ["s1"], "ended_sessions": ["s1"], "phase": "verify"}"#);
        assert_eq!(
            decision(
                &bash(
                    &root,
                    "python3 ~/.claude/skills/implement/scripts/stage.py stay 72"
                ),
                &root
            ),
            ""
        );
    }

    #[test]
    fn a_session_that_stays_is_allowed() {
        let root = repo(
            r#"{"sessions": ["s1"], "ended_sessions": ["s1"], "stay": ["s1"], "phase": "verify"}"#,
        );
        assert_eq!(decision(&bash(&root, "ls"), &root), "");
    }

    #[test]
    fn a_settings_conflict_keeps_the_claude_file_and_warns() {
        let root = repo(r#"{"sessions": ["s1"], "ended_sessions": ["s1"], "phase": "verify"}"#);
        fs::create_dir_all(root.join(".jig")).unwrap();
        fs::write(root.join(".jig/workflow.json"), r#"{"runData": "none"}"#).unwrap();
        let out: Value = serde_json::from_str(&decision(&bash(&root, "ls"), &root)).unwrap();
        assert_eq!(out["hookSpecificOutput"]["permissionDecision"], "deny");
        assert!(out["systemMessage"]
            .as_str()
            .unwrap()
            .contains(r#"- runData: .claude has ".claude/wr", .jig has "none""#));
        let mut other = bash(&root, "ls");
        other["session_id"] = "s2".into();
        let out: Value = serde_json::from_str(&decision(&other, &root)).unwrap();
        assert!(out["systemMessage"].is_string() && out["hookSpecificOutput"].is_null());
    }

    #[test]
    fn the_events_cwd_wins_over_the_fallback() {
        let root = repo(r#"{"sessions": ["s1"], "ended_sessions": ["s1"], "phase": "verify"}"#);
        let elsewhere = scratch("elsewhere");
        assert!(decision(&bash(&root, "ls"), &elsewhere).contains("\"deny\""));
    }

    #[test]
    fn a_repository_without_settings_allows() {
        let root = scratch("bare");
        fs::create_dir_all(root.join(".git")).unwrap();
        assert_eq!(decision(&bash(&root, "ls"), &root), "");
    }
}
