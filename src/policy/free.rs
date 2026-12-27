use super::alone::{words, Word};
use super::stage::{lists, opens_own};
use super::{Call, Denial};
use serde_json::Value;
use std::path::Path;

const SETS_A_SESSION: [&str; 2] = ["JIG_SESSION_ID=", "CLAUDE_CODE_SESSION_ID="];
const BETWEEN_WORDS: &str = ";&|()'\"`";

fn is_jig(program: &str) -> bool {
    program.rsplit('/').next() == Some("jig")
}

fn names_a_session(command: &str) -> bool {
    let said: Vec<&str> = command
        .split(|c: char| c.is_whitespace() || BETWEEN_WORDS.contains(c))
        .filter(|word| !word.is_empty())
        .collect();
    let frees = said
        .windows(2)
        .any(|pair| is_jig(pair[0]) && pair[1] == "free");
    frees && SETS_A_SESSION.iter().any(|set| command.contains(set))
}

pub fn named_holder_denial(command: &str) -> Option<Denial> {
    names_a_session(command).then(|| Denial {
        rule: None,
        reason: "a session can free only its own hold: run `~/.jig/bin/jig free <ticket>` as it is, without naming a session ID".to_string(),
    })
}

fn carries_over(words: &[Word], ticket: &str) -> bool {
    let texts: Vec<&str> = words.iter().map(Word::text).collect();
    let jig = texts.first().is_some_and(|program| is_jig(program));
    jig && match texts[1..] {
        ["implement", named] | ["implement", "--host", _, named] => named == ticket,
        ["advance", named, "--check"] | ["advance", named, "--check", "--oversized"] => {
            named == ticket
        }
        _ => false,
    }
}

fn hands_on(call: &Call, runs: &Path, ticket: &str, launched: bool) -> bool {
    let writes_own = opens_own(call, runs, ticket);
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
    launched_for: impl Fn(&str) -> bool,
) -> Option<Denial> {
    let (ticket, _) = states
        .iter()
        .find(|(_, state)| lists(state, "freed", session))?;
    let launched = launched_for(ticket);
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
            "this session freed {ticket}, so it can't change the run or its code any more. Only the handoff is left: write it, run `~/.jig/bin/jig advance {ticket} --check`, then {next}. A push or pull request is for a fresh session, not this one."
        ),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn refused(call: &Call, launched: bool) -> bool {
        let states = [("7".to_string(), json!({"freed": ["old"]}))];
        free_denial(call, "old", Path::new("/data/runs"), &states, |_| launched).is_some()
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
