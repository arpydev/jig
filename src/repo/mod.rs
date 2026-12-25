mod home;
mod steps;

pub use home::{
    claude_home, helper, node, on_path, quote, same_folder, script, shown_home, skill_file,
    SKILLS_BESIDE_THE_CALLER,
};
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{absolute, Component, Path, PathBuf};

const FILES: [&str; 2] = [".claude/workflow.json", ".jig/workflow.json"];
const MOST_LINKS: u8 = 40;

pub fn realpath(path: &Path) -> PathBuf {
    followed(path, 0)
}

fn followed(path: &Path, links: u8) -> PathBuf {
    let path = absolute(path).unwrap_or_else(|_| path.to_path_buf());
    let mut real = PathBuf::new();
    for part in path.components() {
        if part == Component::ParentDir {
            real.pop();
            continue;
        }
        real.push(part);
        if let Ok(found) = fs::canonicalize(&real) {
            real = found;
        } else if let Ok(target) = fs::read_link(&real) {
            if links < MOST_LINKS {
                real.pop();
                real = followed(&real.join(target), links + 1);
            }
        }
    }
    real
}

pub fn main_checkout(cwd: &Path) -> Option<PathBuf> {
    let mut folder = realpath(cwd);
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

pub fn settings_files(main: &Path) -> Vec<PathBuf> {
    FILES
        .iter()
        .map(|name| main.join(name))
        .filter(|path| path.is_file())
        .collect()
}

fn read(path: &Path) -> Option<Value> {
    let values: Value = serde_json::from_str(&fs::read_to_string(path).ok()?).ok()?;
    values.is_object().then_some(values)
}

fn flat(values: &Value, prefix: &str, out: &mut BTreeMap<String, String>) {
    for (key, value) in values.as_object().into_iter().flatten() {
        let name = format!("{prefix}{key}");
        if value.as_object().is_some_and(|o| !o.is_empty()) {
            flat(value, &format!("{name}."), out);
        } else {
            out.insert(name, value.to_string());
        }
    }
}

fn difference(key: &str, legacy: Option<&String>, neutral: Option<&String>) -> Option<String> {
    match (legacy, neutral) {
        (Some(l), Some(n)) if l != n => Some(format!("- {key}: .claude has {l}, .jig has {n}")),
        (Some(l), None) => Some(format!("- {key}: only .claude has it ({l})")),
        (None, Some(n)) => Some(format!("- {key}: only .jig has it ({n})")),
        _ => None,
    }
}

fn differences(paths: &[PathBuf]) -> Option<String> {
    let [legacy, neutral] = paths else {
        return None;
    };
    let read_both = [read(legacy), read(neutral)];
    let unreadable: Vec<String> = FILES
        .iter()
        .zip(&read_both)
        .filter(|(_, values)| values.is_none())
        .map(|(name, _)| format!("- {name} can't be read as a JSON object"))
        .collect();
    if !unreadable.is_empty() {
        return Some(unreadable.join("\n"));
    }
    let [legacy, neutral] = read_both.map(|values| {
        let mut out = BTreeMap::new();
        flat(&values.unwrap_or_default(), "", &mut out);
        out
    });
    let keys: BTreeSet<&String> = legacy.keys().chain(neutral.keys()).collect();
    let lines: Vec<String> = keys
        .into_iter()
        .filter_map(|key| difference(key, legacy.get(key), neutral.get(key)))
        .collect();
    (!lines.is_empty()).then(|| lines.join("\n"))
}

pub struct Settings {
    pub main: PathBuf,
    pub values: Value,
}

impl Settings {
    pub fn load(cwd: &Path) -> Result<Settings, String> {
        let main =
            main_checkout(cwd).ok_or_else(|| format!("not a git repository: {}", cwd.display()))?;
        let paths = settings_files(&main);
        if let Some(different) = differences(&paths) {
            return Err(format!(
                "{} has two settings files that differ:\n{different}\nMake them the same or delete one, then rerun.",
                main.display()
            ));
        }
        let path = paths
            .first()
            .ok_or_else(|| format!("no settings at {}", main.join(FILES[0]).display()))?;
        let text =
            fs::read_to_string(path).map_err(|e| format!("can't read {}: {e}", path.display()))?;
        let values = serde_json::from_str(&text)
            .map_err(|e| format!("{} is not valid JSON: {e}", path.display()))?;
        Ok(Settings { main, values })
    }

    pub fn for_guard(cwd: &Path) -> Result<Option<(Settings, Option<String>)>, String> {
        let Some(main) = main_checkout(cwd) else {
            return Ok(None);
        };
        let paths = settings_files(&main);
        let Some(first) = paths.first() else {
            return Ok(None);
        };
        let (name, values) = paths
            .iter()
            .find_map(|path| Some((path.strip_prefix(&main).ok()?, read(path)?)))
            .ok_or_else(|| format!("{} can't be read as a JSON object", first.display()))?;
        let warning = differences(&paths).map(|different| {
            format!(
                "Jig: {} has two settings files that differ. Using {} until they are the same or one is deleted; Jig's commands stop until then.\n{different}",
                main.display(),
                name.display()
            )
        });
        Ok(Some((Settings { main, values }, warning)))
    }

    pub fn run_data(&self) -> Result<PathBuf, String> {
        let raw = self
            .values
            .get("runData")
            .and_then(Value::as_str)
            .ok_or("no runData in the project settings")?;
        Ok(self.main.join(expand_user(raw)))
    }

    pub fn worktrees(&self) -> PathBuf {
        match self.values.get("worktreeFolder").and_then(Value::as_str) {
            Some(folder) if !folder.is_empty() => self.main.join(expand_user(folder)),
            _ => PathBuf::from(format!("{}-worktrees", self.main.display())),
        }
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
    fn a_file_whose_folder_does_not_exist_yet_belongs_to_the_checkout_it_would_be_in() {
        let root = scratch("new-folder");
        let main = root.join("main");
        fs::create_dir_all(main.join(".git")).unwrap();
        std::os::unix::fs::symlink(&main, root.join("link")).unwrap();
        for path in ["main/new/deeper/a.py", "link/new/a.py", "main/new/../b.py"] {
            assert_eq!(
                main_checkout(&root.join(path)),
                Some(main.clone()),
                "{path}"
            );
        }
        assert_eq!(main_checkout(&root.join("main/new/../../other/a.py")), None);
        assert_eq!(realpath(&root.join("link/new/a.py")), main.join("new/a.py"));
    }

    #[test]
    fn a_guard_is_told_when_no_settings_file_can_be_read() {
        for text in ["{", "[]"] {
            let root = with_files(Some(text), None);
            let message = Settings::for_guard(&root).err().unwrap();
            assert_eq!(
                message,
                format!(
                    "{} can't be read as a JSON object",
                    root.join(FILES[0]).display()
                )
            );
        }
    }

    fn with_files(legacy: Option<&str>, neutral: Option<&str>) -> PathBuf {
        let root = scratch("two files");
        fs::create_dir_all(root.join(".git")).unwrap();
        for (name, text) in FILES.iter().zip([legacy, neutral]) {
            if let Some(text) = text {
                fs::create_dir_all(root.join(name).parent().unwrap()).unwrap();
                fs::write(root.join(name), text).unwrap();
            }
        }
        root
    }

    #[test]
    fn either_file_or_two_that_agree_are_read_without_a_warning() {
        let (a, b) = (
            r#"{"runData": "x", "docs": {"adr": "y"}}"#,
            r#"{"docs":{"adr":"y"},"runData":"x"}"#,
        );
        for (legacy, neutral) in [(Some(a), None), (None, Some(b)), (Some(a), Some(b))] {
            let root = with_files(legacy, neutral);
            assert_eq!(
                Settings::load(&root).unwrap().runs().unwrap(),
                root.join("x/runs")
            );
            assert_eq!(Settings::for_guard(&root).unwrap().unwrap().1, None);
        }
        assert!(Settings::for_guard(&with_files(None, None))
            .unwrap()
            .is_none());
    }

    #[test]
    fn a_conflict_stops_a_command_with_every_difference() {
        let root = with_files(
            Some(r#"{"version": 1, "docs": {"adr": "a", "glossary": "g"}, "implementers": 2}"#),
            Some(r#"{"version": true, "docs": {"adr": "b", "glossary": "g"}, "ast": {}}"#),
        );
        let message = Settings::load(&root).err().unwrap();
        let lines: Vec<&str> = message.lines().filter(|l| l.starts_with("- ")).collect();
        assert_eq!(
            lines,
            [
                "- ast: only .jig has it ({})",
                r#"- docs.adr: .claude has "a", .jig has "b""#,
                "- implementers: only .claude has it (2)",
                "- version: .claude has 1, .jig has true",
            ]
        );
    }

    #[test]
    fn a_guard_reads_the_neutral_file_when_the_claude_one_is_broken() {
        let root = with_files(Some("{"), Some(r#"{"runData": "x"}"#));
        let (settings, warning) = Settings::for_guard(&root).unwrap().unwrap();
        assert_eq!(settings.runs().unwrap(), root.join("x/runs"));
        assert!(warning.unwrap().contains("Using .jig/workflow.json"));
        assert!(Settings::load(&root)
            .err()
            .unwrap()
            .contains("- .claude/workflow.json can't be read as a JSON object"));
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
