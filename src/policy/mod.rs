use crate::repo::Settings;
use serde_json::{json, Value};
use std::fs;
use std::path::Path;

const STAGE: &str = "~/.claude/skills/implement/scripts/stage.py";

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

pub fn deny_reason(event: &Value, cwd_fallback: &Path) -> Option<String> {
    let session = event
        .get("session_id")
        .and_then(Value::as_str)
        .filter(|s| !s.is_empty())?;
    let cwd = event
        .get("cwd")
        .and_then(Value::as_str)
        .map_or(cwd_fallback, Path::new);
    let runs = Settings::load(cwd).ok()?.runs().ok()?;
    if !runs.is_dir() {
        return None;
    }
    let (ticket, state) = runs_with_state(&runs)
        .into_iter()
        .find(|(_, s)| lists(s, "ended_sessions", session) && !lists(s, "stay", session))?;
    let command = event["tool_input"]
        .get("command")
        .and_then(Value::as_str)
        .unwrap_or("");
    if event["tool_name"] == "Bash" && command.contains("implement/scripts/stage.py") {
        return None;
    }
    let phase = state
        .get("phase")
        .map_or_else(|| "None".to_string(), crate::schedule::py);
    let handoff = runs.join(format!("{ticket}-handoff.md"));
    Some(format!(
        "stage-guard: this session's stage is over ({ticket} moves to the {phase} phase in a fresh session). Only the handoff is left: write {}, run `python3 {STAGE} check {ticket}`, then offer the fresh session with the brief it prints. If the developer says to stay in this session, run `stage.py stay {ticket}`; never run it on your own.",
        handoff.display()
    ))
}

pub fn decision(event: &Value, cwd_fallback: &Path) -> String {
    match deny_reason(event, cwd_fallback) {
        Some(reason) => json!({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                       "permissionDecisionReason": reason}})
        .to_string(),
        None => String::new(),
    }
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
                    "python3 ~/.claude/skills/implement/scripts/stage.py check 72"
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
