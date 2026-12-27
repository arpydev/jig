use super::alone::{words, Word};
use super::{Call, Denial};
use crate::repo::realpath;
use serde_json::Value;
use std::collections::BTreeSet;
use std::path::Path;

const SESSION_VARIABLES: [&str; 2] = ["JIG_SESSION_ID", "CLAUDE_CODE_SESSION_ID"];

fn names_a_session(command: &str) -> bool {
    let said: BTreeSet<&str> = command
        .split(|c: char| !(c.is_alphanumeric() || c == '_'))
        .collect();
    let frees = said.contains("jig") && said.contains("free");
    frees && SESSION_VARIABLES.iter().any(|name| said.contains(name))
}

fn carries_over(words: &[Word], ticket: &str) -> bool {
    let texts: Vec<&str> = words.iter().map(Word::text).collect();
    let jig = texts
        .first()
        .is_some_and(|program| program.rsplit('/').next() == Some("jig"));
    jig && match texts[1..] {
        ["implement", named, ..] => named == ticket,
        ["advance", named, "--check"] | ["advance", named, "--check", "--oversized"] => {
            named == ticket
        }
        _ => false,
    }
}

fn hands_on(call: &Call, runs: &Path, ticket: &str, launched: bool) -> bool {
    let own = |suffix: &str| realpath(&runs.join(format!("{ticket}{suffix}")));
    let writes_own = call
        .opens
        .as_ref()
        .is_some_and(|file| [own("-handoff.md"), own(".md")].contains(file));
    let command = words(&call.command).filter(|words| carries_over(words, ticket));
    let opens_a_stage = command
        .as_ref()
        .is_some_and(|words| words.get(1).is_some_and(|word| word.text() == "implement"));
    let starts = call.offers_session || opens_a_stage;
    writes_own || command.is_some() && !opens_a_stage || starts && !launched
}

pub fn free_denial(
    call: &Call,
    session: &str,
    runs: &Path,
    states: &[(String, Value)],
    launched: bool,
) -> Option<Denial> {
    if names_a_session(&call.command) {
        return Some(Denial {
            rule: None,
            reason: "a session can free only its own hold: run `~/.jig/bin/jig free <ticket>` as it is, without naming a session ID".to_string(),
        });
    }
    let (ticket, _) = states.iter().find(|(_, state)| {
        let freed = state["freed"].as_array();
        freed.is_some_and(|all| all.iter().any(|known| known == session))
    })?;
    if hands_on(call, runs, ticket, launched) {
        return None;
    }
    let next = if launched {
        "`jig` opens the next session when this one ends, so end the turn".to_string()
    } else {
        format!("offer the fresh session, or run `~/.jig/bin/jig implement {ticket}`")
    };
    Some(Denial {
        rule: None,
        reason: format!(
            "this session freed {ticket}, so it can't change the run or its code any more. Only the handoff is left: write it, run `~/.jig/bin/jig advance {ticket} --check`, then {next}."
        ),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn refused(call: &Call, launched: bool) -> bool {
        let states = [("7".to_string(), json!({"freed": ["old"]}))];
        free_denial(call, "old", Path::new("/data/runs"), &states, launched).is_some()
    }

    #[test]
    fn a_session_jig_launched_starts_no_successor_of_its_own() {
        let offers = Call {
            offers_session: true,
            ..Call::default()
        };
        let implements = Call {
            command: "jig implement 7".to_string(),
            ..Call::default()
        };
        for call in [&offers, &implements] {
            assert!(!refused(call, false));
            assert!(refused(call, true));
        }
        let checks = Call {
            command: "~/.jig/bin/jig advance 7 --check".to_string(),
            ..Call::default()
        };
        assert!(!refused(&checks, true));
    }
}
