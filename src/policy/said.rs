use regex::{Captures, Regex};
use std::ops::Range;
use std::sync::LazyLock;

static ADHOC: LazyLock<Regex> = LazyLock::new(|| Regex::new("(?i)adhoc").unwrap());
static OVERRIDE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)override[ \t]+`?([a-z][a-z0-9]*(?:-[a-z0-9]+)+)`?").unwrap());
static ADHOC_FIRST: LazyLock<Regex> = LazyLock::new(|| first(&ADHOC));
static OVERRIDE_FIRST: LazyLock<Regex> = LazyLock::new(|| first(&OVERRIDE));
const PLACEHOLDER: &str = "<reason>";
const AFTER_ADHOC_IN_A_DENY: [[&str; 2]; 3] =
    [["lifts", "the"], ["in", "their"], ["there", "themselves"]];

fn first(word: &Regex) -> Regex {
    Regex::new(&format!(r"\A(?:{})", word.as_str())).unwrap()
}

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
        if line.trim().is_empty() || inside(&quoted, start) {
            continue;
        }
        found.adhoc |= adhoc_at(&text[start..]) && !reads_like_a_deny(&text[start..]);
        found.overrides.extend(override_at(&text[start..]));
    }
    found
}

fn inside(spans: &[Range<usize>], at: usize) -> bool {
    let next = spans.partition_point(|span| span.end <= at);
    spans.get(next).is_some_and(|span| span.start <= at)
}

fn adhoc_at(line: &str) -> bool {
    ADHOC_FIRST.find(line).is_some_and(|word| {
        stands_alone(line, 0, word.end()) && !line[word.end()..].starts_with('`')
    })
}

fn reads_like_a_deny(from_adhoc: &str) -> bool {
    AFTER_ADHOC_IN_A_DENY.iter().any(|next| {
        let words = from_adhoc.split_whitespace().skip(1);
        let words = words.map(|word| word.trim_end_matches(|c: char| c.is_ascii_punctuation()));
        words.take(next.len()).eq(next.iter().copied())
    })
}

fn override_at(line: &str) -> Option<(String, String)> {
    let asked = OVERRIDE_FIRST.captures(line)?;
    if !stands_alone(line, 0, asked.get(0)?.end()) {
        return None;
    }
    let (guard, reason, _) = request(line, &asked);
    let after = &line[asked.get(0)?.end()..];
    (!after.trim_start().starts_with(PLACEHOLDER)).then_some((guard, reason))
}

fn quoted(text: &str) -> Vec<Range<usize>> {
    let mut spans = Vec::new();
    let mut unclosed = Vec::new();
    let mut open_ticks = Vec::new();
    let mut from = 0;
    while let Some(next) = text[from..].chars().next() {
        let span = fence(text, from).or_else(|| match next {
            '`' => Some(ticks(text, from, &mut open_ticks)),
            _ => pair(text, from, next, &mut unclosed),
        });
        match span {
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
    let lead = text[..at].chars().rev();
    lead.take_while(|&c| c != '\n').all(char::is_whitespace)
}

fn run_of(text: &str, at: usize, mark: char) -> usize {
    text[at..].len() - text[at..].trim_start_matches(mark).len()
}

fn closes(line: &str, mark: char, least: usize) -> bool {
    let line = line.trim();
    line.len() >= least && line.chars().all(|c| c == mark)
}

fn fence(text: &str, at: usize) -> Option<Range<usize>> {
    let mark = text[at..].chars().next()?;
    let length = run_of(text, at, mark);
    if !matches!(mark, '`' | '~') || length < 3 || !opens_its_line(text, at) {
        return None;
    }
    let mut end = at;
    for (number, line) in text[at..].split_inclusive('\n').enumerate() {
        end += line.len();
        if number > 0 && closes(line, mark, length) {
            break;
        }
    }
    Some(at..end)
}

fn ticks(text: &str, at: usize, unclosed: &mut Vec<usize>) -> Range<usize> {
    let length = run_of(text, at, '`');
    let mut from = at + length;
    while !unclosed.contains(&length) {
        let Some(found) = text[from..].find('`') else {
            unclosed.push(length);
            break;
        };
        let run = run_of(text, from + found, '`');
        from += found + run;
        if run == length {
            return at..from;
        }
    }
    at..at + length
}

fn pair(text: &str, at: usize, open: char, unclosed: &mut Vec<char>) -> Option<Range<usize>> {
    let close = match open {
        '"' | '\'' => open,
        '“' => '”',
        '‘' => '’',
        _ => return None,
    };
    let apostrophe = matches!(open, '\'' | '‘');
    let joins = |next: Option<char>| apostrophe && next.is_some_and(char::is_alphanumeric);
    let before = text[..at].chars().next_back();
    let after_a_word = open == '"' && before.is_some_and(char::is_alphanumeric);
    if unclosed.contains(&close) || joins(before) || after_a_word {
        return None;
    }
    let inside = at + open.len_utf8();
    let mut ends = text[inside..]
        .match_indices(close)
        .map(|(found, _)| inside + found + close.len_utf8());
    let end = ends.find(|&end| !joins(text[end..].chars().next()));
    if end.is_none() {
        unclosed.push(close);
    }
    Some(at..end?)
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
