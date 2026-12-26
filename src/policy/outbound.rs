use super::Step;
use regex::Regex;
use std::sync::LazyLock;

const PUSH: &str = r"^git(\s+(-C|-c)\s+\S+|\s+--[\w-]+(=\S+)?)*\s+push\b";
const DEEPEST: usize = 1000;

static WRITES: LazyLock<[(Regex, &str); 6]> = LazyLock::new(|| {
    [
        (PUSH, "git push"),
        (
            r"^gh\s+pr\s+(create|comment|review|edit|close|reopen|ready|merge)\b",
            "gh pr write",
        ),
        (
            r"^gh\s+issue\s+(create|comment|edit|close|reopen|transfer|delete)\b",
            "gh issue write",
        ),
        (
            r"^gh\s+release\s+(create|edit|delete|upload)\b",
            "gh release write",
        ),
        (
            r"(?i)^gh\s+api\b.*(\s-X\s*|\s--method\s+)(POST|PATCH|PUT|DELETE)\b",
            "gh api write",
        ),
        (
            r"^gh\s+api\b.*\s(-f|-F|--field|--raw-field|--input)\s",
            "gh api write",
        ),
    ]
    .map(|(pattern, label)| (Regex::new(pattern).unwrap(), label))
});

static TOKENS: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r#"(?s)(?P<gap>\\\n|[ \t\r]+|#[^\n]*)|(?P<word>(?:\\[^\n]|"(?:\\.|[^"\\])*"|'[^']*'|[<>]&|[^\s;&|()`"'\\])+)|."#,
    )
    .unwrap()
});
static SHELL_TEXT: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(^|[ /])(ba|z)?sh( -\S+)* -\w*c$").unwrap());
static RUNNERS: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?s)^(?:(.*/)?(python[\d.]*|(ba|z)?sh|env|exec|command|time|timeout|nohup|nice|sudo|xargs|uv|run)|\w+=.*|-.*|\d+[smh]?|[!{]|do|then|else|elif|if|while|until)$",
    )
    .unwrap()
});
static SUBSTITUTED: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\$\(|`").unwrap());
static BARE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r#"\\(.)|["']"#).unwrap());

pub fn built_in(steps: &[Step]) -> Option<(usize, &'static str)> {
    steps.iter().enumerate().find_map(|(at, step)| {
        let mut writes = WRITES.iter();
        let found = writes.find(|(pattern, _)| {
            let mut readings = step.readings.iter();
            readings.any(|(text, _)| pattern.is_match(text))
        });
        found.map(|(_, label)| (at, *label))
    })
}

fn runs_publish(words: &[String]) -> bool {
    let mut words = words;
    while let Some(first) = words.first().filter(|word| RUNNERS.is_match(word)) {
        let taken = if first == "-W" || first == "-X" { 2 } else { 1 };
        words = &words[taken.min(words.len())..];
    }
    let script = words.first().and_then(|word| word.rsplit('/').next());
    script == Some("publish.py") && !words.iter().any(|word| word == "--dry-run")
}

fn nested(raw: &str, words: &[String]) -> Vec<String> {
    let mut out: Vec<String> = SUBSTITUTED
        .splitn(raw, 2)
        .skip(1)
        .map(str::to_string)
        .collect();
    if SHELL_TEXT.is_match(&words.join(" ")) {
        out.push(raw.strip_prefix(['"', '\'']).unwrap_or(raw).to_string());
    }
    out
}

pub fn publishes(command: &str) -> bool {
    let mut texts = vec![(command.to_string(), 0)];
    while let Some((text, depth)) = texts.pop() {
        let mut words: Vec<String> = Vec::new();
        for token in TOKENS.captures_iter(&format!("{text}\n")) {
            if let Some(raw) = token.name("word") {
                let inner = nested(raw.as_str(), &words).into_iter();
                texts.extend(
                    inner
                        .filter(|_| depth < DEEPEST)
                        .map(|text| (text, depth + 1)),
                );
                words.push(BARE.replace_all(raw.as_str(), "${1}").into_owned());
            } else if token.name("gap").is_none() && !words.is_empty() {
                if runs_publish(&words) {
                    return true;
                }
                words.clear();
            }
        }
    }
    false
}

pub fn question(action: &str, connector: bool) -> String {
    let condition = if connector {
        "this is the wording you agreed"
    } else {
        "you asked for this"
    };
    format!("External write ({action}). Approve only if {condition}.")
}

pub fn overridden(check: &str, reason: &str) -> String {
    format!("Overridden once by the developer: {check} ({reason}).")
}

pub fn failures(names: &[String]) -> Option<String> {
    let mut seen: Vec<&str> = Vec::new();
    for name in names {
        if !seen.contains(&name.as_str()) {
            seen.push(name);
        }
    }
    let listed = seen.join(", ");
    (!seen.is_empty()).then(|| format!("These checks didn't run because they failed: {listed}."))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn publish_py_is_found_however_it_is_run_but_not_when_read() {
        for command in [
            "python3 publish.py x",
            "env A=1 uv run publish.py",
            "echo $(python3 publish.py)",
            "bash -lc \"python3 publish.py\"",
            "timeout 5s python3 -W ignore ./publish.py",
        ] {
            assert!(publishes(command), "{command}");
        }
        for command in ["cat publish.py", "python3 publish.py x --dry-run"] {
            assert!(!publishes(command), "{command}");
        }
    }
}
