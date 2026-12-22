mod report;

use crate::cli::{Command, Failure, Outcome};
use crate::repo::{self, Settings};
use report::{Line, Report};
use std::env;
use std::path::{Path, PathBuf};
use std::process;

const REQUIRED: [&str; 2] = ["git", "python3"];
const OPTIONAL: [(&str, &str); 2] = [
    (
        "gh",
        "needed to install this binary and for tickets on GitHub (https://cli.github.com)",
    ),
    ("claude", "needed to run Jig's skills in Claude Code"),
];
const REPLAY: &str = "replay ";
const LIVE: &str = "not proven: nothing offline can show that a session sends its tool calls to these hooks.
To prove it, start a new session in a throwaway repository that has settings:
run /hooks and check the guards are listed, then ask for a direct file edit. The run guard must deny it.";

pub const COMMAND: Command = Command {
    name: "doctor",
    args: "",
    about: "Checks this machine's Jig and this repository's settings, with a fix for each problem. Changes nothing.",
    run: command,
};

fn on_path(program: &str) -> bool {
    env::var_os("PATH")
        .is_some_and(|path| env::split_paths(&path).any(|folder| folder.join(program).is_file()))
}

struct Install {
    home: PathBuf,
    core: Option<PathBuf>,
}

enum Probe {
    Ran { passed: bool, lines: Vec<String> },
    NotRun(Line),
}

impl Install {
    fn find() -> Install {
        let home = repo::claude_home();
        let core = home
            .join("skills/setup-workflow")
            .canonicalize()
            .ok()
            .and_then(|skill| skill.ancestors().nth(2).map(Path::to_path_buf));
        Install { home, core }
    }

    fn probe(&self, cwd: &Path, script: &str, args: &[&str]) -> Probe {
        let not_checked = |why: &str| Probe::NotRun(Line::Note(format!("not checked: {why}")));
        let Some(core) = &self.core else {
            return not_checked("Jig isn't installed");
        };
        let path = core.join(script);
        if !path.is_file() {
            return not_checked(&format!("{} doesn't exist", path.display()));
        }
        match process::Command::new("python3")
            .arg(path)
            .args(args)
            .current_dir(cwd)
            .output()
        {
            Ok(out) => {
                let text = |bytes: &[u8]| -> Vec<String> {
                    let text = String::from_utf8_lossy(bytes);
                    text.lines().map(str::to_string).collect()
                };
                let mut lines = text(&out.stdout);
                if lines.is_empty() {
                    lines.extend(text(&out.stderr).pop());
                }
                Probe::Ran {
                    passed: out.status.success(),
                    lines,
                }
            }
            Err(e) => not_checked(&format!("python3 can't run: {e}")),
        }
    }

    fn reinstall(&self) -> String {
        self.core.as_ref().map_or_else(
            || "in your clone of Jig, run ./install.sh".to_string(),
            |core| repo::quote(&core.join("install.sh").to_string_lossy()),
        )
    }
}

fn programs() -> Vec<Line> {
    let required = REQUIRED.iter().map(|name| {
        if on_path(name) {
            Line::Ok((*name).to_string())
        } else {
            Line::Fail(
                format!("{name} not found"),
                format!("install {name} and put it on your PATH"),
            )
        }
    });
    let optional = OPTIONAL.iter().map(|(name, why)| {
        if on_path(name) {
            Line::Ok((*name).to_string())
        } else {
            Line::Note(format!("{name} not found: {why}"))
        }
    });
    required.chain(optional).collect()
}

fn status(line: &str) -> (&str, &str) {
    line.split_once(' ')
        .map_or((line, ""), |(word, rest)| (word, rest.trim_start()))
}

fn binary(install: &Install, cwd: &Path) -> Vec<Line> {
    let (passed, lines) = match install.probe(cwd, "scripts/binary.py", &["check"]) {
        Probe::Ran { passed, lines } => (passed, lines),
        Probe::NotRun(line) => return vec![line],
    };
    let fix = format!(
        "run {} (if the file is your own, move it away first)",
        install.reinstall()
    );
    let read = |line: &String| match status(line) {
        ("ok", rest) if passed => Line::Ok(rest.to_string()),
        ("note", rest) if passed => Line::Note(rest.to_string()),
        ("FAIL", rest) => Line::Fail(rest.to_string(), fix.clone()),
        _ => Line::Fail(line.clone(), fix.clone()),
    };
    lines.iter().map(read).collect()
}

fn project(install: &Install, cwd: &Path) -> Vec<Line> {
    let Some(main) = repo::main_checkout(cwd) else {
        return vec![Line::Note(format!(
            "not a git repository: {}",
            cwd.display()
        ))];
    };
    let files = repo::settings_files(&main);
    let Some(path) = files.first() else {
        return vec![Line::Note(format!(
            "no settings in {}. To set it up: jig init",
            main.display()
        ))];
    };
    let edit = format!("edit {}", path.display());
    if let Err(problem) = Settings::load(cwd) {
        return vec![Line::Fail(problem, edit)];
    }
    match install.probe(cwd, "skills/setup-workflow/scripts/settings.py", &["check"]) {
        Probe::Ran { passed: true, .. } => {
            vec![Line::Ok(format!("settings pass: {}", path.display()))]
        }
        Probe::Ran { lines, .. } => lines
            .into_iter()
            .map(|problem| Line::Fail(problem, edit.clone()))
            .collect(),
        Probe::NotRun(line) => vec![line],
    }
}

fn summed(passed: usize, what: &str, failed: Vec<String>, fix: &str) -> Vec<Line> {
    if failed.is_empty() && passed == 0 {
        return vec![Line::Note("not checked".to_string())];
    }
    let mut lines = Vec::new();
    if passed > 0 {
        lines.push(Line::Ok(format!("{passed} {what}")));
    }
    lines.extend(
        failed
            .into_iter()
            .map(|f| Line::Fail(f, format!("run {fix}"))),
    );
    lines
}

fn guards(install: &Install, cwd: &Path) -> (Vec<Line>, Vec<Line>) {
    let fix = install.reinstall();
    if install.core.is_none() {
        let missing = format!("Jig isn't installed in {}", install.home.display());
        let replay = Line::Note("not checked: Jig isn't installed".to_string());
        return (vec![Line::Fail(missing, fix)], vec![replay]);
    }
    let (clean, lines) = match install.probe(cwd, "scripts/doctor.py", &[]) {
        Probe::Ran { passed, lines } => (passed, lines),
        Probe::NotRun(line) => return (vec![line.clone()], vec![line]),
    };
    let count = |replay: bool| {
        lines
            .iter()
            .filter(|l| matches!(status(l), ("ok", rest) if rest.starts_with(REPLAY) == replay))
            .count()
    };
    let (replayed, mut registered): (Vec<String>, Vec<String>) = lines
        .iter()
        .filter_map(|l| match status(l) {
            ("FAIL", rest) => Some(rest.to_string()),
            _ => None,
        })
        .partition(|problem| problem.starts_with(REPLAY));
    if !clean && replayed.is_empty() && registered.is_empty() {
        registered.push(format!(
            "the guard check stopped: {}",
            lines.last().map_or("it said nothing", String::as_str)
        ));
    }
    (
        summed(count(false), "hook entries and links", registered, &fix),
        summed(count(true), "calls decided as expected", replayed, &fix),
    )
}

fn command(cwd: &Path, args: &[String]) -> Outcome {
    if !args.is_empty() {
        return Err(Failure::Usage);
    }
    let install = Install::find();
    let (registered, replayed) = guards(&install, cwd);
    Report(vec![
        ("Programs", programs()),
        ("Binary", binary(&install, cwd)),
        ("Project", project(&install, cwd)),
        ("Guards registered", registered),
        ("Guards answering (replayed offline)", replayed),
        (
            "Guards enforcing in a live session",
            vec![Line::Note(LIVE.to_string())],
        ),
    ])
    .outcome()
}
