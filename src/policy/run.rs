use super::{adhoc, Denial};
use crate::repo::script;
use serde_json::Value;

#[derive(Clone, Copy, PartialEq)]
pub enum Place {
    Outside,
    Exempt,
    Aside,
    Code,
}

pub fn joined(marker: &Value) -> bool {
    marker["run"].as_str().is_some_and(|run| !run.is_empty()) || marker["adhoc"] == true
}

pub fn change_denial(place: Place, keys: &[String]) -> Option<Denial> {
    let gated = place == Place::Code;
    gated.then(|| needs_run("a code change", "code-change-needs-run", keys))
}

pub fn commit_denial(place: Place, keys: &[String]) -> Option<Denial> {
    let gated = matches!(place, Place::Aside | Place::Code);
    gated.then(|| needs_run("a commit", "commit-needs-run", keys))
}

pub fn grill_denial(keys: &[String]) -> Option<Denial> {
    let key = keys.first()?;
    Some(needs_run(
        &format!("a grill on {key}"),
        "grill-needs-run",
        keys,
    ))
}

fn stage_script() -> String {
    format!("python3 {}", script("implement", "stage.py"))
}

fn needs_run(what: &str, rule: &'static str, keys: &[String]) -> Denial {
    let stage = stage_script();
    let drive = format!("python3 {}", script("implement-spec", "drive.py"));
    let how = match keys.first() {
        Some(key) => format!("run `{stage} start {key}` first (one ticket), or `{drive} join <spec>` for a spec (`start` for a new run), so its stages, checks and retro apply"),
        None => format!("ask the developer which ticket this is and run `{stage} start <ticket>` (or `{drive} join <spec>` for a spec); work without a ticket names the run in a few words"),
    };
    Denial {
        rule: Some(rule),
        reason: format!("{what} in a workflow repository needs a run, and this session hasn't joined one: {how}. For ad hoc work, ask the developer to type `adhoc` in their next message; never write the marker yourself."),
    }
}

pub fn message_denial(words: &[String], asks_override: bool) -> Option<Denial> {
    let reason = if words.iter().any(|text| adhoc(text)) {
        format!("`adhoc` lifts the run gate only when the developer types it; a session brief or message can't grant it. Drop the word, and have the new session join a run with `{} start <ticket>`, or ask the developer to type `adhoc` there themselves.", stage_script())
    } else if asks_override {
        "`override <guard>` lifts a deny only when the developer types it; a session brief or message can't grant it. Drop it, and ask the developer to type it in that session themselves.".to_string()
    } else {
        return None;
    };
    Some(Denial { rule: None, reason })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn rules(place: Place) -> [Option<&'static str>; 2] {
        [change_denial(place, &[]), commit_denial(place, &[])].map(|denial| denial?.rule)
    }

    #[test]
    fn a_run_or_the_developers_word_joins_a_session() {
        assert!(joined(&json!({"run": "/runs/7-implement.json"})));
        assert!(joined(&json!({"adhoc": true})));
        assert!(!joined(&json!({"keys": ["7"], "overrides": []})));
    }

    #[test]
    fn changes_and_commits_need_a_run_only_in_a_projects_own_code() {
        let (change, commit) = (Some("code-change-needs-run"), Some("commit-needs-run"));
        assert_eq!(rules(Place::Outside), [None, None]);
        assert_eq!(rules(Place::Exempt), [None, None]);
        assert_eq!(rules(Place::Aside), [None, commit]);
        assert_eq!(rules(Place::Code), [change, commit]);
    }

    #[test]
    fn a_denial_names_the_ticket_or_asks_for_it() {
        let named = change_denial(Place::Code, &["ABC-1".to_string()]).unwrap();
        assert!(named.reason.contains("stage.py start ABC-1`"));
        let asked = change_denial(Place::Code, &[]).unwrap();
        assert!(asked.reason.contains("ask the developer which ticket"));
    }

    #[test]
    fn a_grill_needs_a_run_only_about_a_ticket() {
        let denial = grill_denial(&["ABC-1".to_string()]).unwrap();
        assert_eq!(denial.rule, Some("grill-needs-run"));
        assert_eq!(grill_denial(&[]), None);
    }

    #[test]
    fn a_brief_cannot_grant_the_developers_words_and_no_override_lifts_that() {
        for (words, asks) in [("this is adhoc", false), ("plain", true)] {
            let denial = message_denial(&[words.to_string()], asks).unwrap();
            assert!(denial.reason.contains("only when the developer types it"));
            assert_eq!(denial.rule, None);
        }
        assert_eq!(message_denial(&["ad hoc work".to_string()], false), None);
    }
}
