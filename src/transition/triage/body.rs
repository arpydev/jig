use crate::runs::replace;
use std::path::Path;

const START: &str = "<!-- jig: left review findings -->";
const END: &str = "<!-- /jig: left review findings -->";

fn section(text: &str) -> Option<(&str, &str)> {
    let (first, rest) = text.split_once('\n')?;
    if first.trim_end() != START {
        return None;
    }
    let mut offset = 0;
    for line in rest.split_inclusive('\n') {
        if line.trim_end() == END {
            let after = &rest[offset + line.len()..];
            let after = after
                .strip_prefix("\r\n")
                .or_else(|| after.strip_prefix('\n'));
            return Some((
                &rest[..offset],
                after.unwrap_or(&rest[offset + line.len()..]),
            ));
        }
        offset += line.len();
    }
    None
}

pub(crate) fn contains(text: &str, lines: &[String]) -> bool {
    match section(text) {
        Some((section, _)) => section.lines().eq(lines.iter().map(String::as_str)),
        None => lines.is_empty() && !text.starts_with(START),
    }
}

pub(super) fn update(path: &Path, lines: &[String]) -> Result<(), String> {
    let before = super::saved(path)?.unwrap_or_default();
    let original = match section(&before) {
        Some((_, original)) => original,
        None if before.starts_with(START) => {
            return Err(format!(
                "{} has an unclosed Jig findings section",
                path.display()
            ));
        }
        None => &before,
    };
    let after = if lines.is_empty() {
        original.to_owned()
    } else {
        format!("{START}\n{}\n{END}\n\n{original}", lines.join("\n"))
    };
    if after == before {
        return Ok(());
    }
    replace(path, after).map_err(|e| format!("can't write {}: {e}", path.display()))
}
