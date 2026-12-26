use super::shell::without_heredocs;
use super::Denial;
use regex::Regex;
use std::sync::LazyLock;

static SINGLE: LazyLock<Regex> = LazyLock::new(|| Regex::new("'[^']*'").unwrap());
static DOUBLE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r#""(?:\\.|[^"\\])*""#).unwrap());
static LOOKUP: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"(^|[\s;|&(])=[^\s]").unwrap());
static GLOB: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r#"--\w[\w-]*=[^\s'"]*[*?\[]"#).unwrap());
static FLAGS_IN_A_VARIABLE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r#"(^|[\s;&|(])(?:export\s+|local\s+)?[A-Za-z_]\w*=("-[^"'\n]*\s-[^"'\n]*"|'-[^"'\n]*\s-[^"'\n]*')"#,
    )
    .unwrap()
});

fn denial(reason: String) -> Denial {
    Denial { rule: None, reason }
}

pub fn zsh_denial(command: &str) -> Option<Denial> {
    let bare = without_heredocs(command);
    let unquoted = SINGLE.replace_all(&bare, "''");
    let unquoted = DOUBLE.replace_all(&unquoted, "\"\"");
    let mut problems = Vec::new();
    if LOOKUP.is_match(&unquoted) {
        problems.push("a word starting with '=' (zsh runs it as a command lookup), e.g. echo '-----' instead of echo =====");
    }
    if GLOB.is_match(&unquoted) {
        problems.push("an unquoted glob in a --flag=value argument, e.g. '--include=*.ts'");
    }
    if !problems.is_empty() {
        let quoted = problems.join("; or ");
        return Some(denial(format!("The shell is zsh. Quote {quoted}.")));
    }
    FLAGS_IN_A_VARIABLE.is_match(&bare).then(|| {
        denial("The shell is zsh, which won't split a variable holding several flags. Write the flags out, or use AWS_PROFILE/AWS_REGION env vars.".to_string())
    })
}
