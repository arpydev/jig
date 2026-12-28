use regex::Regex;
use std::sync::LazyLock;

const WHOLE: [&str; 8] = [
    r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|npm_[A-Za-z0-9]{30,}",
    r"(?:AKIA|ASIA)[A-Z0-9]{16}",
    r"xox[abposr]-[A-Za-z0-9-]{10,}",
    r"glpat-[A-Za-z0-9_-]{20,}",
    r"AIza[A-Za-z0-9_-]{35}",
    r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+",
    r"(?s)-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\z)",
    r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{20,}=*",
];

const AFTER_A_NAME: [&str; 7] = [
    r"(^|[^A-Za-z0-9]|\\[nrt])(?:sk-[A-Za-z0-9_-]{20,}|(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{20,})",
    r#"(?i)(authorization["']?\s*[:=]\s*["']?(?:token|basic|bearer)\s+)[A-Za-z0-9._~+/-]{8,}=*"#,
    r#"(\bcurl\b(?:[^\n]|\\\n)*?\s(?:-u|--user)[ =]?["'][^:"'\n]+:)[^"'\n$][^"'\n]*"#,
    r#"(\bcurl\b(?:[^\n]|\\\n)*?\s(?:-u|--user)[ =]?[^\s"':]+:)[^\s"'$]+"#,
    r#"(?i)((?:password|passwd|secret|token|api[_-]?key|access[_-]?key|account[_-]?key)\s*[:=]\s*")[^"\\\n$<{\[(][^"\\\n]{7,}(")"#,
    r#"(?i)((?:password|passwd|secret|token|api[_-]?key|access[_-]?key|account[_-]?key)\\*["']?\s*[:=]\s*\\*["']?|--(?:password|token|api-key)[ =]["']?)[^\s"'(),;<>\[\]{}$]{7,}[^\s"'(),;<>\[\]{}$\\]"#,
    r"([a-z][a-z0-9+.-]*://[^/\s:@]+:)[^/\s@]+(@)",
];

fn compiled<const N: usize>(patterns: [&str; N]) -> [Regex; N] {
    patterns.map(|pattern| Regex::new(pattern).expect("the pattern is fixed"))
}

static WHOLE_PATTERNS: LazyLock<[Regex; 8]> = LazyLock::new(|| compiled(WHOLE));
static NAMED_PATTERNS: LazyLock<[Regex; 7]> = LazyLock::new(|| compiled(AFTER_A_NAME));

pub fn removed(text: &str) -> String {
    let whole = WHOLE_PATTERNS.iter().fold(text.to_string(), |text, found| {
        found.replace_all(&text, "[removed]").into_owned()
    });
    NAMED_PATTERNS.iter().fold(whole, |text, found| {
        found.replace_all(&text, "${1}[removed]${2}").into_owned()
    })
}
