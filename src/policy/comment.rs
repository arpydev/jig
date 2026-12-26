use super::Denial;
use std::path::Path;

const HASH: [&str; 5] = ["py", "sh", "bash", "zsh", "rb"];
const SLASH: [&str; 18] = [
    "ts", "tsx", "mts", "cts", "js", "jsx", "mjs", "cjs", "go", "java", "kt", "cs", "swift", "rs",
    "c", "h", "cc", "cpp",
];
const HEADER: &str = "hpp";
const SHOWN: usize = 80;

pub fn may_add(path: &Path, text: &str) -> Option<String> {
    let ext = path.extension()?.to_str()?;
    let marked = if HASH.contains(&ext) {
        text.contains('#')
    } else {
        (SLASH.contains(&ext) || ext == HEADER) && (text.contains("//") || text.contains("/*"))
    };
    marked.then(|| format!(".{ext}"))
}

pub fn added<'a>(new: &'a [String], old: &[String]) -> Option<&'a str> {
    let count =
        |lines: &[String], line: &String| lines.iter().filter(|known| *known == line).count();
    new.iter()
        .find(|line| count(new, line) > count(old, line))
        .map(String::as_str)
        .filter(|line| !line.is_empty())
}

pub fn denial(line: &str) -> Denial {
    let shown: String = line.chars().take(SHOWN).collect();
    Denial {
        rule: Some("no-comments"),
        reason: format!("no comments (codebase-design): this adds `{shown}`. Let a name carry it; say what a test pins in its name; move a decision to an ADR; file an issue for a known gap."),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn jig_starts_python_for_the_same_files_ratchet_reads() {
        let ratchet = include_str!("../../skills/setup-workflow/scripts/ratchet.py");
        let named = |set: &str| {
            let start = ratchet.find(&format!("{set} = {{")).unwrap();
            let written = ratchet[start..].split(['{', '}']).nth(1).unwrap();
            let mut found: Vec<&str> = written.split('"').skip(1).step_by(2).collect();
            found.sort_unstable();
            found
        };
        let dotted = |exts: &[&str]| {
            let mut all: Vec<String> = exts.iter().map(|ext| format!(".{ext}")).collect();
            all.sort_unstable();
            all
        };
        assert_eq!(named("HASH"), dotted(&HASH));
        assert_eq!(named("SLASH"), dotted(&[&SLASH[..], &[HEADER]].concat()));
    }
}
