use super::alone::{carries_on, edits_pr_body, words};
use super::shell::without_heredocs;
use super::{Call, Denial};
use crate::repo::realpath;
use regex::Regex;
use serde_json::Value;
use std::collections::BTreeSet;
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

static OPENS_PR: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^gh\s+pr\s+(create|new)\b").unwrap());
static WORD: LazyLock<Regex> = LazyLock::new(|| {
    let redirect = r"\d*>&\d*|&>";
    let separator = r"[;|&\n]+";
    let word = r#"(?:\\.|'[^']*'|"(?:\\.|[^"\\])*"|[^\s'"\\;|&])+"#;
    Regex::new(&format!("(?s){redirect}|{separator}|{word}")).unwrap()
});
static HEAD_FLAG: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^(?:--head(?:=|$)|-[dfew]*H=?)(\S*)$").unwrap());

pub struct Opening {
    pub folder: PathBuf,
    pub head: Option<String>,
}

fn unquoted(word: &str) -> String {
    word.replace(['\'', '"'], "")
}

fn branch_named(value: &str) -> Option<String> {
    let unread = value.is_empty() || value.contains(['$', '`']);
    let branch = value.rsplit(':').next()?;
    (!unread).then(|| branch.to_string())
}

fn head_of(words: &[&str]) -> Option<String> {
    let mut words = words.iter().map(|word| unquoted(word));
    let mut head = None;
    while let Some(word) = words.next() {
        let Some(flag) = HEAD_FLAG.captures(&word) else {
            continue;
        };
        let value = match &flag[1] {
            "" => words.next().unwrap_or_default(),
            joined => joined.to_string(),
        };
        head = branch_named(&value);
    }
    head
}

fn creates(words: &[&str]) -> bool {
    words.windows(3).any(|three| {
        unquoted(three[0]) == "gh" && three[1] == "pr" && matches!(three[2], "create" | "new")
    })
}

fn heads(command: &str) -> Vec<Option<String>> {
    let command = without_heredocs(command).replace("\\\n", " ");
    let words: Vec<&str> = WORD.find_iter(&command).map(|word| word.as_str()).collect();
    let separates = |word: &&str| word.chars().all(|c| ";|&\n".contains(c));
    let heads: Vec<Option<String>> = words
        .split(separates)
        .filter(|words| creates(words))
        .map(head_of)
        .collect();
    if heads.is_empty() {
        vec![None]
    } else {
        heads
    }
}

pub fn opens_pr(call: &Call) -> Vec<Opening> {
    let heads = heads(&call.command);
    let readings = call.steps.iter().flat_map(|step| &step.readings);
    readings
        .filter(|(text, _)| OPENS_PR.is_match(text))
        .flat_map(|(_, folder)| {
            heads.iter().map(|head| Opening {
                folder: folder.clone(),
                head: head.clone(),
            })
        })
        .collect()
}

const SENDS_OUT: [&[&str]; 4] = [
    &["git", "push"],
    &["gh", "pr", "create"],
    &["gh", "pr", "new"],
    &["gh", "pr", "edit"],
];

pub fn push_denial(command: &str) -> Option<Denial> {
    let said: BTreeSet<&str> = command
        .split(|c: char| !(c.is_alphanumeric() || c == '_'))
        .collect();
    let sends = |words: &&[&str]| words.iter().all(|word| said.contains(word));
    SENDS_OUT.iter().any(sends).then(|| Denial {
        rule: None,
        reason: "this stage runs in the background, where nobody can say yes to a push or a pull request, so a command that mentions `git` and `push`, or `gh pr create` or `gh pr edit`, is refused however it is written. Finish the stage without it: the session the ticket was started in makes the push and the pull request after the developer's yes. If this command does neither, write it without those words, such as a commit message in a file (`git commit -F <file>`).".to_string(),
    })
}

pub fn lists(state: &Value, key: &str, session: &str) -> bool {
    state[key]
        .as_array()
        .is_some_and(|all| all.iter().any(|known| known == session))
}

pub fn stage_over(state: &Value, session: &str) -> bool {
    lists(state, "ended_sessions", session) && !lists(state, "stay", session)
}

pub fn is_the_launch(fits: bool, session: Option<&str>, launch: Option<&str>, asked: &str) -> bool {
    fits && session.or(launch) == Some(asked)
}

pub fn stage_denial(
    call: &Call,
    session: &str,
    runs: &Path,
    states: &[(String, Value)],
) -> Option<Denial> {
    if let Some(denial) = taken_denial(session, states) {
        return Some(denial);
    }
    let member = states
        .iter()
        .find(|(_, state)| lists(state, "sessions", session));
    if let Some(denial) = member.and_then(|(ticket, _)| leaves_the_stages(call, ticket)) {
        return Some(denial);
    }
    let (ticket, state) = states
        .iter()
        .find(|(_, state)| stage_over(state, session))?;
    (!hands_over(call, runs, ticket)).then(|| over(runs, ticket, state))
}

pub fn taken_denial(session: &str, states: &[(String, Value)]) -> Option<Denial> {
    let (ticket, _) = states
        .iter()
        .find(|(_, state)| lists(state, "taken_over", session))?;
    Some(Denial {
        rule: None,
        reason: format!(
            "another session took over {ticket} from this one, on the developer's yes, so this session can't change the run any more: every tool is refused here. Tell the developer, and end the turn."
        ),
    })
}

fn over(runs: &Path, ticket: &str, state: &Value) -> Denial {
    let phase = state
        .get("phase")
        .map_or_else(|| "None".to_string(), crate::schedule::py);
    let handoff = runs.join(format!("{ticket}-handoff.md"));
    Denial {
        rule: Some("stage-over"),
        reason: format!(
            "this session's stage is over ({ticket} moves to the {phase} phase in a fresh session). Only the handoff is left: write {}, run `~/.jig/bin/jig advance {ticket} --check`, then offer the fresh session with the brief it prints. `jig implement {ticket}` carries the run on from here; it, `jig advance`, `jig triage`, `git push` and `gh pr create` are allowed too, plus `gh pr edit` using this run’s saved body, each as a command on its own with those words unquoted. If the developer says to stay in this session, run `stage.py stay {ticket}`; never run it on your own.",
            handoff.display()
        ),
    }
}

fn joins(brief: &str, ticket: &str) -> bool {
    let start = format!(r#"stage\.py['"]?\s+start\s+{}\b"#, regex::escape(ticket));
    Regex::new(&start).is_ok_and(|start| start.is_match(brief))
}

fn leaves_the_stages(call: &Call, ticket: &str) -> Option<Denial> {
    let reason = if call.messages_session {
        format!("{ticket} is an implement run, and its work goes to a fresh session through its stage, never to another session. For a scope change run `~/.jig/bin/jig advance {ticket} <phase> --reopen`; at a stage end, `~/.jig/bin/jig advance {ticket} <phase>`. Ask the developer here if you are blocked.")
    } else {
        let brief = call.brief.as_deref()?;
        if !brief.contains(ticket) || joins(brief, ticket) {
            return None;
        }
        format!("this session brief names {ticket} but doesn't join its run. Use the brief `~/.jig/bin/jig advance {ticket} --check` prints, which starts with `stage.py start {ticket}`; for a scope change run `~/.jig/bin/jig advance {ticket} <phase> --reopen` first.")
    };
    Some(Denial {
        rule: Some("work-stays-in-stages"),
        reason,
    })
}

pub(super) fn opens_own(call: &Call, runs: &Path, ticket: &str) -> bool {
    let own = |suffix: &str| realpath(&runs.join(format!("{ticket}{suffix}")));
    call.opens
        .as_ref()
        .is_some_and(|file| [own("-handoff.md"), own(".md")].contains(file))
}

fn hands_over(call: &Call, runs: &Path, ticket: &str) -> bool {
    call.offers_session
        || call.command.contains("implement/scripts/stage.py")
        || opens_own(call, runs, ticket)
        || words(&call.command).is_some_and(|words| {
            carries_on(&words)
                || edits_pr_body(
                    &words,
                    &realpath(&runs.join(format!("{ticket}-pr-body.md"))),
                )
        })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn rule_in(state: &Value, session: &str, call: &Call) -> Option<&'static str> {
        let states = [("7".to_string(), state.clone())];
        stage_denial(call, session, Path::new("/data/runs"), &states).and_then(|denial| denial.rule)
    }

    fn rule(session: &str, call: &Call) -> Option<&'static str> {
        let state = json!({"phase": "build", "sessions": ["over", "stayed", "open"],
                           "ended_sessions": ["over", "stayed"], "stay": ["stayed"]});
        rule_in(&state, session, call)
    }

    fn ran(command: &str) -> Call {
        Call {
            command: command.to_string(),
            ..Call::default()
        }
    }

    fn opened(file: &str) -> Call {
        Call {
            opens: Some(PathBuf::from(file)),
            ..Call::default()
        }
    }

    #[test]
    fn only_a_session_whose_stage_ended_is_held_to_the_handoff() {
        assert_eq!(rule("over", &Call::default()), Some("stage-over"));
        for session in ["stayed", "open", "stranger"] {
            assert_eq!(rule(session, &Call::default()), None, "{session}");
        }
        assert_eq!(
            rule_in(&json!({"run": "7"}), "over", &Call::default()),
            None
        );
    }

    #[test]
    fn a_taken_over_session_may_not_even_hand_over() {
        let state = json!({"phase": "build", "sessions": ["old"], "ended_sessions": ["old"],
                           "taken_over": ["old"], "stay": []});
        let runs_stage_py = ran("python3 ~/.claude/skills/implement/scripts/stage.py stay 7");
        let states = [("7".to_string(), state)];
        let denied =
            |session, call: &Call| stage_denial(call, session, Path::new("/data/runs"), &states);
        for call in [Call::default(), runs_stage_py, ran("git push")] {
            let denial = denied("old", &call).expect("refused");
            assert_eq!(denial.rule, None);
            assert!(denial.reason.contains("took over"), "{}", denial.reason);
        }
        assert!(denied("new", &Call::default()).is_none());
    }

    #[test]
    fn an_ended_session_may_still_hand_over() {
        let offers = Call {
            offers_session: true,
            ..Call::default()
        };
        let stage = ran("python3 ~/.claude/skills/implement/scripts/stage.py stay 7");
        let own = [opened("/data/runs/7-handoff.md"), opened("/data/runs/7.md")];
        for call in [offers, stage].iter().chain(&own) {
            assert_eq!(rule("over", call), None);
        }
        assert_eq!(
            rule("over", &opened("/data/runs/8-handoff.md")),
            Some("stage-over")
        );
        assert_eq!(rule("over", &ran("git commit -m x")), Some("stage-over"));
    }

    #[test]
    fn a_runs_work_leaves_only_through_its_stages() {
        let message = Call {
            messages_session: true,
            ..Call::default()
        };
        let brief = |text: &str| Call {
            brief: Some(text.to_string()),
            ..Call::default()
        };
        assert_eq!(rule("open", &message), Some("work-stays-in-stages"));
        assert_eq!(
            rule("open", &brief("Build 7")),
            Some("work-stays-in-stages")
        );
        for text in ["Run `stage.py start 7`, then build 7", "Unrelated work"] {
            assert_eq!(rule("open", &brief(text)), None, "{text}");
        }
        assert_eq!(rule("stranger", &message), None);
    }

    #[test]
    fn a_push_or_a_pull_request_is_known_by_its_words() {
        for command in [
            "git -C x push",
            "echo git; echo push",
            "gh pr new",
            "gh pr edit 1 --body-file body.md",
        ] {
            assert!(push_denial(command).is_some(), "{command}");
        }
        for command in ["git pushed", "git_push", "gh pr view"] {
            assert!(push_denial(command).is_none(), "{command}");
        }
    }
}
