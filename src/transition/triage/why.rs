use regex::Regex;
use std::sync::LazyLock;

static COMMENT: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"(?s)<!--.*?(?:-->|$)").unwrap());
static CELL: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"(?:\\.|[`]+|\|)").unwrap());

fn has_extra_cell(text: &str) -> bool {
    let mut tokens = CELL
        .find_iter(text)
        .map(|found| found.as_str())
        .collect::<Vec<_>>()
        .into_iter();
    while let Some(token) = tokens.next() {
        if token == "|" {
            return true;
        }
        if token.starts_with('`') {
            if let Some(end) = tokens.as_slice().iter().position(|close| *close == token) {
                tokens.nth(end);
            }
        }
    }
    false
}

pub(super) fn usable(text: &str) -> bool {
    if has_extra_cell(text) {
        return false;
    }
    let visible = COMMENT.replace_all(text, "");
    let reason = visible.trim_matches(|c: char| c.is_whitespace() || matches!(c, '*' | '`' | '_'));
    !["n/a", "na", "none", "tbd", "todo"]
        .iter()
        .any(|word| reason.eq_ignore_ascii_case(word))
        && reason.chars().any(char::is_alphanumeric)
}
