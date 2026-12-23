use std::env;
use std::fs;
use std::os::unix::fs::PermissionsExt as _;
use std::path::{absolute, Path, PathBuf};

pub const SKILLS_BESIDE_THE_CALLER: &str = "JIG_SKILLS";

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

pub fn helper(skill: &str, name: &str) -> PathBuf {
    folder(SKILLS_BESIDE_THE_CALLER).map_or_else(
        || skill_file(skill, name),
        |skills| skills.join(skill).join(name),
    )
}

fn newest(versions: Vec<PathBuf>) -> Option<PathBuf> {
    let number = |path: &PathBuf| -> Vec<u32> {
        let name = path.file_name().unwrap_or_default().to_string_lossy();
        name.split(|c: char| !c.is_ascii_digit())
            .filter_map(|part| part.parse().ok())
            .collect()
    };
    versions.into_iter().max_by_key(number)
}

pub fn node() -> PathBuf {
    let found = || {
        let installs = folder("HOME")?.join(".nvm/versions/node");
        let versions = fs::read_dir(installs).ok()?.flatten();
        let programs = versions.map(|version| version.path());
        let usable = programs.filter(|version| version.join("bin/node").exists());
        Some(newest(usable.collect())?.join("bin/node"))
    };
    let installed = if on_path("node") { None } else { found() };
    installed.unwrap_or_else(|| PathBuf::from("node"))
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
    fn the_newest_node_is_picked_by_number_not_by_spelling() {
        let versions = ["/n/v9.11.2", "/n/v22.4.0", "/n/v22.10.0"].map(PathBuf::from);
        assert_eq!(
            newest(versions.to_vec()),
            Some(PathBuf::from("/n/v22.10.0"))
        );
        assert_eq!(newest(Vec::new()), None);
    }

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
