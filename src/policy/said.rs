use regex::{Captures, Regex};
use std::ops::Range;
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

#[derive(Debug, Default, PartialEq)]
pub struct Lifting {
    pub adhoc: bool,
    pub overrides: Vec<(String, String)>,
}

pub fn lifting(text: &str) -> Lifting {
    let quoted = quoted(text);
    let mut found = Lifting::default();
    let mut from = 0;
    for line in text.split_inclusive('\n') {
        let start = from + line.len() - line.trim_start().len();
        from += line.len();
        if line.trim().is_empty() || quoted.iter().any(|span| span.contains(&start)) {
            continue;
        }
        found.adhoc |= ADHOC
            .find_at(text, start)
            .is_some_and(|word| word.start() == start && stands_alone(text, start, word.end()));
        found.overrides.extend(override_at(text, start));
    }
    found
}

fn override_at(text: &str, start: usize) -> Option<(String, String)> {
    let asked = OVERRIDE.captures_at(text, start)?;
    let all = asked.get(0)?;
    if all.start() != start || !stands_alone(text, start, all.end()) {
        return None;
    }
    let (guard, reason, _) = request(text, &asked);
    Some((guard, reason))
}

fn quoted(text: &str) -> Vec<Range<usize>> {
    let mut spans = Vec::new();
    let mut from = 0;
    while let Some(next) = text[from..].chars().next() {
        match fence(text, from).or_else(|| pair(text, from, next)) {
            Some(span) => {
                from = span.end;
                spans.push(span);
            }
            None => from += next.len_utf8(),
        }
    }
    spans
}

fn opens_its_line(text: &str, at: usize) -> bool {
    let lead = text[..at].rsplit('\n').next().unwrap_or_default();
    lead.trim().is_empty()
}

fn fence(text: &str, at: usize) -> Option<Range<usize>> {
    let marker = ["```", "~~~"]
        .into_iter()
        .find(|marker| text[at..].starts_with(marker))?;
    if !opens_its_line(text, at) {
        return None;
    }
    let inside = at + marker.len();
    let mut closers = text[inside..]
        .match_indices(marker)
        .map(|(found, _)| inside + found);
    let closer = closers.find(|&found| opens_its_line(text, found));
    Some(at..closer.map_or(text.len(), |found| found + marker.len()))
}

fn pair(text: &str, at: usize, open: char) -> Option<Range<usize>> {
    let close = match open {
        '`' | '"' | '\'' => open,
        '“' => '”',
        '‘' => '’',
        _ => return None,
    };
    let apostrophe = matches!(open, '\'' | '‘');
    let joins = |next: Option<char>| apostrophe && next.is_some_and(char::is_alphanumeric);
    if joins(text[..at].chars().next_back()) {
        return None;
    }
    let inside = at + open.len_utf8();
    let mut ends = text[inside..]
        .match_indices(close)
        .map(|(found, _)| inside + found + close.len_utf8());
    let end = ends.find(|&end| !joins(text[end..].chars().next()))?;
    Some(at..end)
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
