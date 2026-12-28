const SHELL_READS: &str = r"'\$`;&|<>(){}*?![]#";
const PUSH_FLAGS: [&str; 3] = ["-u", "--set-upstream", "--force-with-lease"];
const ENDS_A_COMMAND: [&str; 4] = [";", "|", "&&", "\n"];

fn quoted(rest: &str, quote: char) -> Option<(&str, &str)> {
    let (inside, after) = rest.split_once(quote)?;
    let expands = quote == '"' && inside.contains(['$', '`', '\\']);
    (!expands).then_some((inside, after))
}

#[derive(Default)]
pub struct Word {
    text: String,
    quoted: bool,
}

impl Word {
    pub fn text(&self) -> &str {
        &self.text
    }
}

pub fn words(command: &str) -> Option<Vec<Word>> {
    let mut words = vec![Word::default()];
    let mut rest = command.trim();
    let mut between = true;
    while let Some(next) = rest.chars().next() {
        rest = &rest[next.len_utf8()..];
        if next == ' ' || next == '\t' {
            if !between {
                words.push(Word::default());
            }
            between = true;
            continue;
        }
        between = false;
        let word = words.last_mut()?;
        if next == '\'' || next == '"' {
            let (inside, after) = quoted(rest, next)?;
            word.text.push_str(inside);
            word.quoted = true;
            rest = after;
        } else if next.is_whitespace() || SHELL_READS.contains(next) {
            return None;
        } else {
            word.text.push(next);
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

pub fn carries_on(words: &[Word]) -> bool {
    let unquoted = |places: &[usize]| places.iter().all(|&place| !words[place].quoted);
    let texts: Vec<&str> = words.iter().map(|word| word.text.as_str()).collect();
    match texts[..] {
        ["git", "-C", folder, "push", ref args @ ..] => {
            unquoted(&[0, 1, 3]) && asked_about(folder) && plain_push(args)
        }
        ["git", "push", ref args @ ..] => unquoted(&[0, 1]) && plain_push(args),
        ["gh", "pr", "create", ..] => unquoted(&[0, 1, 2]),
        [program, "implement" | "advance" | "triage", ..] => is_jig(program),
        _ => false,
    }
}

pub(super) fn edits_pr_body(words: &[Word], file: &std::path::Path) -> bool {
    let [gh, pr, edit, number, flag, body] = words else {
        return false;
    };
    [gh, pr, edit, flag].iter().all(|word| !word.quoted)
        && [gh.text(), pr.text(), edit.text(), flag.text()] == ["gh", "pr", "edit", "--body-file"]
        && number.text().parse::<u64>().is_ok_and(|number| number > 0)
        && crate::repo::realpath(std::path::Path::new(body.text())) == file
}

pub fn is_jig(program: &str) -> bool {
    program.rsplit('/').next() == Some("jig")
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
