use regex::{Captures, Regex};
use std::sync::LazyLock;

static ADHOC: LazyLock<Regex> = LazyLock::new(|| Regex::new("(?i)adhoc").unwrap());
static OVERRIDE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)override[ \t]+`?([a-z][a-z0-9]*(?:-[a-z0-9]+)+)`?").unwrap());

fn in_a_word(c: char) -> bool {
    c.is_alphanumeric() || c == '_' || c == '-'
}

fn stands_alone(text: &str, start: usize, end: usize) -> bool {
    !text[..start].chars().next_back().is_some_and(in_a_word)
        && !text[end..].chars().next().is_some_and(in_a_word)
}

pub fn adhoc(text: &str) -> bool {
    ADHOC
        .find_iter(text)
        .any(|found| stands_alone(text, found.start(), found.end()))
}

fn request(text: &str, found: &Captures) -> (String, String, usize) {
    let end = found.get(0).map_or(text.len(), |all| all.end());
    let rest = &text[end..];
    let line = if rest.starts_with([' ', '\t']) {
        rest.split('\n').next().unwrap_or_default()
    } else {
        ""
    };
    (
        found[1].to_lowercase(),
        line.trim().to_string(),
        end + line.len(),
    )
}

pub fn overrides(text: &str) -> Vec<(String, String)> {
    let mut asked = Vec::new();
    let mut from = 0;
    while let Some(found) = OVERRIDE.captures_at(text, from) {
        let (start, end) = found.get(0).map_or((0, 0), |all| (all.start(), all.end()));
        if stands_alone(text, start, end) {
            let (guard, reason, next) = request(text, &found);
            asked.push((guard, reason));
            from = next;
        } else {
            from = start + 1;
        }
    }
    asked
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn adhoc_counts_only_as_a_word_of_its_own() {
        for (text, expected) in [
            ("AdHoc: a typo", true),
            ("`adhoc`", true),
            ("ad hoc", false),
            ("non-adhoc", false),
            ("adhoc_run", false),
            ("adhocly, but adhoc", true),
        ] {
            assert_eq!(adhoc(text), expected, "{text}");
        }
    }

    #[test]
    fn an_override_names_a_guard_and_takes_the_rest_of_its_line() {
        let asked = |text| overrides(text);
        let one = |guard: &str, reason: &str| (guard.to_string(), reason.to_string());
        assert_eq!(
            asked("Override `Run-Guard` a typo \nand override git-guard"),
            [one("run-guard", "a typo"), one("git-guard", "")]
        );
        assert_eq!(
            asked("override stage-guard override run-guard"),
            [one("stage-guard", "override run-guard")]
        );
        for text in [
            "override run",
            "xoverride run-guard",
            "override run-guard_x",
        ] {
            assert_eq!(asked(text), [], "{text}");
        }
    }
}
