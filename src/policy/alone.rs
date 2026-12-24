const SHELL_READS: &str = r"'\$`;&|<>(){}*?![]#";
const PUSH_FLAGS: [&str; 3] = ["-u", "--set-upstream", "--force-with-lease"];
const ENDS_A_COMMAND: [&str; 4] = [";", "|", "&&", "\n"];

fn quoted(rest: &str, quote: char) -> Option<(&str, &str)> {
    let (inside, after) = rest.split_once(quote)?;
    let expands = quote == '"' && inside.contains(['$', '`', '\\']);
    (!expands).then_some((inside, after))
}

pub fn words(command: &str) -> Option<Vec<String>> {
    let mut words = vec![String::new()];
    let mut rest = command.trim();
    let mut between = true;
    while let Some(next) = rest.chars().next() {
        rest = &rest[next.len_utf8()..];
        if next == ' ' || next == '\t' {
            if !between {
                words.push(String::new());
            }
            between = true;
            continue;
        }
        between = false;
        let word = words.last_mut()?;
        if next == '\'' || next == '"' {
            let (inside, after) = quoted(rest, next)?;
            word.push_str(inside);
            rest = after;
        } else if next.is_whitespace() || SHELL_READS.contains(next) {
            return None;
        } else {
            word.push(next);
        }
    }
    Some(words)
}

fn plain_push(args: &[&str]) -> bool {
    let known = |arg: &&str| PUSH_FLAGS.contains(arg) || !arg.starts_with('-');
    args.iter().all(known)
}

pub fn asked_about(folder: &str) -> bool {
    !folder.is_empty() && !ENDS_A_COMMAND.iter().any(|sign| folder.contains(sign))
}

pub fn carries_on(words: &[String]) -> bool {
    let words: Vec<&str> = words.iter().map(String::as_str).collect();
    match words[..] {
        ["git", "-C", folder, "push", ref args @ ..] => asked_about(folder) && plain_push(args),
        ["git", "push", ref args @ ..] => plain_push(args),
        ["gh", "pr", "create", ..] => true,
        [program, "implement" | "advance", ..] => program.rsplit('/').next() == Some("jig"),
        _ => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::Value;

    #[test]
    fn an_ended_session_runs_only_what_carries_the_run_on() {
        let cases = include_str!("../../tests/fixtures/stage-over/commands.json");
        let cases: Value = serde_json::from_str(cases).unwrap();
        for (answer, expected) in [("allowed", true), ("denied", false)] {
            for command in cases[answer].as_array().unwrap() {
                let command = command.as_str().unwrap();
                let allowed = words(command).is_some_and(|words| carries_on(&words));
                assert_eq!(allowed, expected, "{command}");
            }
        }
    }
}
