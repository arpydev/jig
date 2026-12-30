use super::alone::is_jig;
use super::shell::{closed_tokens, tokens};
use super::Denial;
use regex::Regex;
use std::sync::LazyLock;

const SHELLS: [&str; 4] = ["sh", "bash", "zsh", "dash"];
const ONLY_MENTIONS: [&str; 31] = [
    "cat", "cd", "cp", "diff", "du", "echo", "egrep", "fgrep", "for", "gh", "git", "grep", "head",
    "ls", "mkdir", "mv", "printf", "pwd", "rg", "rm", "rsync", "sort", "tail", "tar", "touch",
    "tree", "type", "ugrep", "uniq", "wc", "which",
];
const RUNS_THE_NEXT_WORD: [&str; 12] = [
    "!", "do", "else", "elif", "if", "nohup", "sudo", "then", "time", "timeout", "until", "while",
];

static REACHES: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"127\.0\.0\.1:\d+/p/|jig_key_\d+|\bcode=[0-9a-f]{32}\b|#key=[0-9a-f]{32}\b",
        r"|(?i:jig-action-key)\W{0,4}[0-9a-f]{32}\b",
    ))
    .unwrap()
});
static USES_THE_SECOND_KEY: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r#"(?i)jig-action-key['"`]?\s*[:,]\s*\S|localStorage\S{0,20}jig-action-key"#)
        .unwrap()
});

fn named(word: &str, names: &[&str]) -> bool {
    let name = word.rsplit('/').next().unwrap_or_default();
    names.contains(&name)
}

fn is_sign(word: &str) -> bool {
    !word.is_empty() && word.chars().all(|c| "();<>|&\n`{}".contains(c))
}

fn redirects(word: &str) -> bool {
    word.contains(['<', '>']) && word.chars().all(|c| "<>&".contains(c))
}

fn commands(mut words: Vec<String>) -> Vec<Vec<String>> {
    let mut to_a_file = false;
    words.retain(|word| {
        let target = std::mem::replace(&mut to_a_file, redirects(word));
        !target && !to_a_file
    });
    let commands = words.split(|word| is_sign(word));
    commands.map(<[String]>::to_vec).collect()
}

fn mentions(words: &[String]) -> bool {
    let leads = |word: &String| {
        named(word, &RUNS_THE_NEXT_WORD)
            || word.contains('=')
            || word.starts_with(|c: char| c.is_ascii_digit())
    };
    let program = words.iter().find(|word| !leads(word));
    program.is_none_or(|word| named(word, &ONLY_MENTIONS))
}

fn starts_ui(words: &[String]) -> bool {
    let long = |word: &String| word.starts_with("--");
    let asks = |args: &[String]| {
        let ui = args.iter().position(|word| word == "ui");
        ui.is_some_and(|ui| (0..ui).all(|at| long(&args[at]) || at > 0 && long(&args[at - 1])))
    };
    (0..words.len()).any(|at| is_jig(&words[at]) && asks(&words[at + 1..]))
}

fn runs_a_script(words: &[String]) -> bool {
    words
        .windows(2)
        .any(|pair| pair[0].starts_with('-') && pair[0].ends_with('c') && runs_ui(&pair[1]))
}

fn runs_ui(command: &str) -> bool {
    let command = command.replace("\\\n", "");
    let words = tokens(&command);
    let shell = words.iter().position(|word| named(word, &SHELLS));
    let harmless =
        |words: &[String]| shell.is_none() && closed_tokens(&command).is_some() && mentions(words);
    shell.is_some_and(|at| runs_a_script(&words[at..]))
        || commands(words)
            .iter()
            .any(|words| starts_ui(words) && !harmless(words))
}

fn only_mentions(command: &str) -> bool {
    let words = closed_tokens(command).unwrap_or_default();
    !words.is_empty()
        && !words.iter().any(|word| named(word, &SHELLS))
        && commands(words).iter().all(|words| mentions(words))
}

fn reaches(command: &str, sent: &[String]) -> bool {
    let holds = |known: &Regex| sent.iter().any(|text| known.is_match(text));
    holds(&REACHES) || holds(&USES_THE_SECOND_KEY) && !only_mentions(command)
}

pub fn page_denial(command: &str, sent: &[String]) -> Option<Denial> {
    (reaches(command, sent) || runs_ui(command)).then(|| Denial {
        rule: None,
        reason: "`jig ui` and its page are for the developer: an agent doesn't start it or call it. Ask the developer to do it there.".to_string(),
    })
}
