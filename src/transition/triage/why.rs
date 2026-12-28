use regex::Regex;
use std::sync::LazyLock;

static SPACE_ENTITY: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)&(?:nbsp|ensp|emsp|thinsp|tab|newline|#0*(?:9|10|13|32|160)|#x0*(?:9|a|d|20|a0));",
    )
    .unwrap()
});
static TOKEN: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"(?:\\.|[`]+|\||<)").unwrap());

fn outside_code(text: &str) -> impl Iterator<Item = regex::Match<'_>> {
    let mut tokens = TOKEN.find_iter(text).collect::<Vec<_>>().into_iter();
    std::iter::from_fn(move || {
        let token = tokens.next()?;
        if token.as_str().starts_with('`') {
            if let Some(end) = tokens
                .as_slice()
                .iter()
                .position(|close| close.as_str() == token.as_str())
            {
                tokens.nth(end);
            }
        }
        Some(token)
    })
}

pub(super) fn without_comments(text: &str) -> String {
    let mut result = String::new();
    let mut start = 0;
    for token in outside_code(text) {
        let at = token.start();
        if at >= start && text[at..].starts_with("<!--") {
            result.push_str(&text[start..at]);
            start = text[at..]
                .find("-->")
                .map_or(text.len(), |end| at + end + 3);
        }
    }
    result.push_str(&text[start..]);
    result
}

pub(super) fn escape_html(text: &str) -> String {
    let mut result = String::new();
    let mut start = 0;
    for token in outside_code(text).filter(|token| token.as_str() == "<") {
        result.push_str(&text[start..token.start()]);
        result.push_str("&lt;");
        start = token.end();
    }
    result.push_str(&text[start..]);
    result
}

pub(super) fn usable(text: &str) -> bool {
    if outside_code(text).any(|token| token.as_str() == "|") {
        return false;
    }
    let visible = without_comments(text);
    let visible = SPACE_ENTITY.replace_all(&visible, "");
    let reason = visible.trim_matches(|c: char| c.is_whitespace() || matches!(c, '*' | '`' | '_'));
    !["n/a", "na", "none", "tbd", "todo"]
        .iter()
        .any(|word| reason.eq_ignore_ascii_case(word))
        && reason.chars().any(char::is_alphanumeric)
}
