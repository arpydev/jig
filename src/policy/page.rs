use super::alone::is_jig;
use super::shell::tokens;
use super::Denial;
use regex::Regex;
use std::sync::LazyLock;

const SHELLS: [&str; 4] = ["sh", "bash", "zsh", "dash"];

static REACHES: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"127\.0\.0\.1:\d+/p/|jig_key_\d+|\bcode=[0-9a-f]{32}\b").unwrap());

fn a_shell(word: &str) -> bool {
    word.rsplit('/')
        .next()
        .is_some_and(|name| SHELLS.contains(&name))
}

fn runs_ui(command: &str) -> bool {
    let words = tokens(command);
    let in_a_shell = words.iter().position(|word| a_shell(word));
    let scripts = in_a_shell.map_or(&[][..], |at| &words[at..]);
    words
        .windows(2)
        .any(|pair| is_jig(&pair[0]) && pair[1] == "ui")
        || scripts
            .windows(2)
            .any(|pair| pair[0].starts_with('-') && pair[0].ends_with('c') && runs_ui(&pair[1]))
}

pub fn page_denial(command: &str, sent: &[String]) -> Option<Denial> {
    let reaches = sent.iter().any(|text| REACHES.is_match(text));
    (reaches || runs_ui(command)).then(|| Denial {
        rule: None,
        reason: "`jig ui` and its page are for the developer: an agent doesn't start it or call it. Ask the developer to do it there.".to_string(),
    })
}
