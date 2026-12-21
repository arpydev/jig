use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};

pub fn main_checkout(cwd: &Path) -> Option<PathBuf> {
    let mut folder = fs::canonicalize(cwd).ok()?;
    loop {
        let dot_git = folder.join(".git");
        if dot_git.is_dir() {
            return Some(folder);
        }
        if dot_git.is_file() {
            let text = fs::read_to_string(&dot_git).ok()?;
            let trimmed = text.trim();
            let pointer = trimmed.strip_prefix("gitdir:").unwrap_or(trimmed).trim();
            let mut gitdir = folder.join(pointer);
            let common = gitdir.join("commondir");
            if common.is_file() {
                let rel = fs::read_to_string(common).ok()?;
                gitdir = gitdir.join(rel.trim());
            }
            return fs::canonicalize(gitdir)
                .ok()?
                .parent()
                .map(Path::to_path_buf);
        }
        if !folder.pop() {
            return None;
        }
    }
}

pub fn expand_user(path: &str) -> PathBuf {
    if path == "~" || path.starts_with("~/") {
        if let Ok(home) = std::env::var("HOME") {
            return PathBuf::from(home).join(path.trim_start_matches('~').trim_start_matches('/'));
        }
    }
    PathBuf::from(path)
}

pub struct Settings {
    pub main: PathBuf,
    pub values: Value,
}

impl Settings {
    pub fn load(cwd: &Path) -> Result<Settings, String> {
        let main =
            main_checkout(cwd).ok_or_else(|| format!("not a git repository: {}", cwd.display()))?;
        let path = main.join(".claude").join("workflow.json");
        let text =
            fs::read_to_string(&path).map_err(|_| format!("no settings at {}", path.display()))?;
        let values = serde_json::from_str(&text)
            .map_err(|e| format!("{} is not valid JSON: {e}", path.display()))?;
        Ok(Settings { main, values })
    }

    pub fn run_data(&self) -> Result<PathBuf, String> {
        let raw = self
            .values
            .get("runData")
            .and_then(Value::as_str)
            .ok_or("no runData in the project settings")?;
        let path = expand_user(raw);
        Ok(if path.is_absolute() {
            path
        } else {
            self.main.join(path)
        })
    }

    pub fn runs(&self) -> Result<PathBuf, String> {
        Ok(self.run_data()?.join("runs"))
    }

    pub fn implementers(&self) -> usize {
        match self.values.get("implementers") {
            Some(Value::Number(n)) => n
                .as_u64()
                .and_then(|n| usize::try_from(n).ok())
                .unwrap_or(1),
            Some(Value::String(s)) => s.trim().parse().unwrap_or(1),
            _ => 1,
        }
    }
}

#[cfg(test)]
pub mod testing {
    use std::fs;
    use std::path::PathBuf;
    use std::sync::atomic::{AtomicUsize, Ordering};

    static COUNTER: AtomicUsize = AtomicUsize::new(0);

    pub fn scratch(label: &str) -> PathBuf {
        let n = COUNTER.fetch_add(1, Ordering::SeqCst);
        let dir = std::env::temp_dir().join(format!("jig-test-{}-{label}-{n}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        fs::canonicalize(dir).unwrap()
    }
}

#[cfg(test)]
mod tests {
    use super::testing::scratch;
    use super::*;

    #[test]
    fn a_plain_checkout_is_its_own_main() {
        let root = scratch("plain");
        fs::create_dir_all(root.join(".git")).unwrap();
        fs::create_dir_all(root.join("a/b")).unwrap();
        assert_eq!(main_checkout(&root.join("a/b")), Some(root));
    }

    #[test]
    fn a_linked_worktree_resolves_to_the_main_checkout_through_commondir() {
        let root = scratch("linked");
        let main = root.join("main");
        let gitdir = main.join(".git/worktrees/w");
        fs::create_dir_all(&gitdir).unwrap();
        fs::write(gitdir.join("commondir"), "../..\n").unwrap();
        let work = root.join("work");
        fs::create_dir_all(&work).unwrap();
        fs::write(work.join(".git"), format!("gitdir: {}\n", gitdir.display())).unwrap();
        assert_eq!(main_checkout(&work), Some(main));
    }

    #[test]
    fn outside_a_repository_there_is_no_main() {
        assert_eq!(main_checkout(&scratch("none")), None);
    }

    #[test]
    fn relative_run_data_lives_in_the_main_checkout_and_implementers_default_to_one() {
        let root = scratch("settings");
        fs::create_dir_all(root.join(".git")).unwrap();
        fs::create_dir_all(root.join(".claude")).unwrap();
        fs::write(
            root.join(".claude/workflow.json"),
            r#"{"runData": ".claude/wr"}"#,
        )
        .unwrap();
        let settings = Settings::load(&root).unwrap();
        assert_eq!(settings.runs().unwrap(), root.join(".claude/wr/runs"));
        assert_eq!(settings.implementers(), 1);
    }

    #[test]
    fn implementers_read_as_number_or_text() {
        let as_number = Settings {
            main: PathBuf::new(),
            values: serde_json::json!({"implementers": 4}),
        };
        let as_text = Settings {
            main: PathBuf::new(),
            values: serde_json::json!({"implementers": "3"}),
        };
        assert_eq!((as_number.implementers(), as_text.implementers()), (4, 3));
    }
}
