use crate::runs::replace;
use regex::Regex;
use std::path::Path;
use std::sync::LazyLock;

static FENCE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^ {0,3}(`{3,}|~{3,})(.*)$").unwrap());
static LISTED: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"^- Leaves \**[SC]\d+\**\s*\[(?i:criteri(?:on|a)) \d+",
        r"(?:(?:\s*,\s*|\s+and\s+)\d+)*\]\**(?:\s+.*?)?\s+Reason:\s+\S"
    ))
    .unwrap()
});

#[derive(Default)]
struct Markdown<'a> {
    fence: Option<&'a str>,
    comment: bool,
}

impl<'a> Markdown<'a> {
    fn visible(&mut self, mut line: &'a str) -> bool {
        if let Some(fence) = self.fence {
            let closer = FENCE
                .captures(line)
                .is_some_and(|parts| parts[1].starts_with(fence) && parts[2].trim().is_empty());
            if closer {
                self.fence = None;
            }
            return false;
        }
        if !self.comment {
            if let Some(parts) = FENCE.captures(line) {
                let mark = parts.get(1).unwrap().as_str();
                if !mark.starts_with('`') || !parts[2].contains('`') {
                    self.fence = Some(mark);
                    return false;
                }
            }
        }
        let mut visible = !self.comment;
        loop {
            let marker = if self.comment { "-->" } else { "<!--" };
            let Some((_, rest)) = line.split_once(marker) else {
                break;
            };
            visible = false;
            self.comment = !self.comment;
            line = rest;
        }
        visible
    }

    fn unclosed(&self) -> bool {
        self.comment || self.fence.is_some()
    }
}

pub(crate) fn contains(text: &str, lines: &[String]) -> bool {
    let mut markdown = Markdown::default();
    let visible: Vec<_> = text.lines().filter(|line| markdown.visible(line)).collect();
    lines
        .iter()
        .all(|line| visible.iter().any(|own| own.trim_end() == line))
}

pub(super) fn update(path: &Path, lines: &[String]) -> Result<(), String> {
    let before = super::saved(path)?.unwrap_or_default();
    let mut markdown = Markdown::default();
    let mut kept: Vec<_> = before
        .lines()
        .filter(|line| !markdown.visible(line) || !LISTED.is_match(line))
        .collect();
    if !lines.is_empty() && markdown.unclosed() {
        return Err(format!(
            "{} has an unclosed Markdown fence or comment",
            path.display()
        ));
    }
    kept.extend(lines.iter().map(String::as_str));
    let mut after = kept.join("\n");
    if !after.is_empty() {
        after.push('\n');
    }
    if after == before {
        return Ok(());
    }
    replace(path, after).map_err(|e| format!("can't write {}: {e}", path.display()))
}
