use super::Denial;
use regex::Regex;
use std::path::Path;
use std::sync::LazyLock;

static DECISION_FOLDER: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)/(adr|adrs|decisions)/").unwrap());
static DECISION_NAME: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"(?i)^ADR[-_]?\d+").unwrap());

pub fn doc_kind(path: &Path) -> Option<&'static str> {
    let name = path.file_name()?.to_string_lossy();
    if name == "GLOSSARY.md" {
        return Some("glossary");
    }
    let adr = DECISION_FOLDER.is_match(&path.to_string_lossy()) || DECISION_NAME.is_match(&name);
    adr.then_some("adr")
}

pub fn docs_denial(path: &Path, repository: &Path, home: &Path, kind: &str) -> Option<Denial> {
    if home.starts_with(repository) || path.starts_with(home) {
        return None;
    }
    let label = if kind == "glossary" {
        "glossary"
    } else {
        "ADRs"
    };
    Some(Denial {
        rule: Some("docs-outside-repo"),
        reason: format!(
            "This project keeps its {label} outside the repository, at {}. Write it there instead.",
            home.display()
        ),
    })
}
