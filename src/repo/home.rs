use std::env;
use std::fs;
use std::os::unix::fs::PermissionsExt as _;
use std::path::{absolute, Path, PathBuf};

pub fn on_path(program: &str) -> bool {
    env::var_os("PATH").is_some_and(|path| {
        env::split_paths(&path).any(|folder| {
            folder
                .join(program)
                .metadata()
                .is_ok_and(|file| file.is_file() && file.permissions().mode() & 0o111 != 0)
        })
    })
}

pub fn same_folder(a: &Path, b: &Path) -> bool {
    a == b || matches!((fs::canonicalize(a), fs::canonicalize(b)), (Ok(a), Ok(b)) if a == b)
}

pub fn quote(path: &str) -> String {
    let safe = |c: char| c.is_ascii_alphanumeric() || "_@%+=:,./-".contains(c);
    if !path.is_empty() && path.chars().all(safe) {
        return path.to_string();
    }
    format!("'{}'", path.replace('\'', r#"'"'"'"#))
}

fn shown(claude_home: Option<PathBuf>, user_home: &Path) -> String {
    match claude_home.filter(|home| !same_folder(home, &user_home.join(".claude"))) {
        Some(home) => {
            let home = absolute(&home).unwrap_or(home);
            home.to_string_lossy().into_owned()
        }
        None => "~/.claude".to_string(),
    }
}

fn script_in(claude_home: Option<PathBuf>, user_home: &Path, relative: &str) -> String {
    let path = format!("{}/{relative}", shown(claude_home, user_home));
    if path.starts_with("~/") {
        return path;
    }
    quote(&path)
}

pub fn shown_home() -> String {
    shown(folder("CLAUDE_HOME"), &folder("HOME").unwrap_or_default())
}

fn folder(key: &str) -> Option<PathBuf> {
    env::var_os(key)
        .filter(|value| !value.is_empty())
        .map(PathBuf::from)
}

pub fn claude_home() -> PathBuf {
    folder("CLAUDE_HOME").unwrap_or_else(|| folder("HOME").unwrap_or_default().join(".claude"))
}

pub fn skill_file(skill: &str, name: &str) -> PathBuf {
    claude_home().join("skills").join(skill).join(name)
}

pub fn script(skill: &str, name: &str) -> String {
    script_in(
        folder("CLAUDE_HOME"),
        &folder("HOME").unwrap_or_default(),
        &format!("skills/{skill}/scripts/{name}"),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_script_is_named_under_the_claude_home_and_quoted_for_the_shell() {
        let named =
            |home: Option<&str>| script_in(home.map(PathBuf::from), Path::new("/me"), "a.py");
        assert_eq!(named(None), "~/.claude/a.py");
        assert_eq!(named(Some("/me/.claude")), "~/.claude/a.py");
        assert_eq!(named(Some("/opt/claude")), "/opt/claude/a.py");
        assert_eq!(named(Some("/my home")), "'/my home/a.py'");
        assert_eq!(named(Some("/it's")), r#"'/it'"'"'s/a.py'"#);
    }
}
