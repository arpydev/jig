use crate::cli::{Command, Failure, Outcome};
use crate::repo::{self, Settings};
use serde_json::{json, Value};
use std::fs;
use std::io::Write as _;
use std::path::Path;
use std::process;

const FILE: &str = ".claude/workflow.json";
const TRACKERS: [&str; 3] = ["github", "gitlab", "other"];
const RUNNERS: [(&str, &str); 5] = [
    ("pnpm-lock.yaml", "pnpm"),
    ("yarn.lock", "yarn run"),
    ("bun.lockb", "bun run"),
    ("bun.lock", "bun run"),
    ("package-lock.json", "npm run"),
];

pub const COMMAND: Command = Command {
    name: "init",
    args: "[--checks <command>] [--tracker github|gitlab|other] [--run-data <folder>] [--private] [--dry-run]",
    about: "Sets up this repository: writes its project settings from what the repository shows.",
    run: command,
};

#[derive(Default)]
struct Options {
    checks: Option<String>,
    tracker: Option<String>,
    run_data: Option<String>,
    private: bool,
    dry: bool,
}

impl Options {
    fn parse(args: &[String]) -> Result<Options, Failure> {
        let mut options = Options::default();
        let mut rest = args.iter();
        while let Some(arg) = rest.next() {
            let mut value = || {
                rest.next()
                    .filter(|v| !v.trim().is_empty())
                    .cloned()
                    .ok_or(Failure::Usage)
            };
            match arg.as_str() {
                "--checks" => options.checks = Some(value()?),
                "--tracker" => options.tracker = Some(value()?),
                "--run-data" => options.run_data = Some(value()?),
                "--private" => options.private = true,
                "--dry-run" => options.dry = true,
                _ => return Err(Failure::Usage),
            }
        }
        match &options.tracker {
            Some(tracker) if !TRACKERS.contains(&tracker.as_str()) => Err(Failure::Usage),
            _ => Ok(options),
        }
    }
}

fn git(main: &Path, args: &[&str]) -> String {
    process::Command::new("git")
        .arg("-C")
        .arg(main)
        .args(args)
        .output()
        .ok()
        .filter(|out| out.status.success())
        .map_or_else(String::new, |out| {
            String::from_utf8_lossy(&out.stdout).trim().to_string()
        })
}

struct Found {
    remote: String,
    files: Vec<String>,
    check_script: bool,
}

impl Found {
    fn read(main: &Path) -> Found {
        let package: Option<Value> = fs::read_to_string(main.join("package.json"))
            .ok()
            .and_then(|text| serde_json::from_str(&text).ok());
        Found {
            remote: git(main, &["remote", "get-url", "origin"]),
            files: git(main, &["-c", "core.quotePath=false", "ls-files"])
                .lines()
                .map(str::to_string)
                .collect(),
            check_script: package.is_some_and(|p| p["scripts"]["check"].is_string()),
        }
    }

    fn tracker(&self) -> Option<String> {
        ["github", "gitlab"]
            .iter()
            .find(|name| self.remote.contains(&format!("{name}.com")))
            .map(ToString::to_string)
    }

    fn checks(&self) -> Option<String> {
        let runner = RUNNERS
            .iter()
            .find(|(lock, _)| self.files.iter().any(|f| f == lock))
            .map_or("npm run", |(_, runner)| runner);
        self.check_script.then(|| format!("{runner} check"))
    }

    fn glossary(&self) -> &str {
        self.files
            .iter()
            .find(|f| matches!(f.rsplit('/').next(), Some("GLOSSARY.md" | "CONTEXT.md")))
            .map_or("GLOSSARY.md", String::as_str)
    }

    fn adr(&self) -> &str {
        self.files
            .iter()
            .filter(|f| Path::new(f).extension().is_some_and(|e| e == "md"))
            .filter_map(|f| f.rsplit_once('/').map(|(folder, _)| folder))
            .find(|folder| *folder == "adr" || folder.ends_with("/adr"))
            .unwrap_or("docs/adr")
    }

    fn verify_skill(&self, name: &str) -> String {
        self.files
            .iter()
            .filter_map(|f| f.strip_prefix(".claude/skills/")?.split('/').next())
            .find(|skill| skill.starts_with("verify-"))
            .map_or_else(
                || format!("verify-{}", name.replace(char::is_whitespace, "-")),
                str::to_string,
            )
    }
}

fn settings(main: &Path, options: &Options) -> Result<Value, String> {
    let found = Found::read(main);
    let name = main
        .file_name()
        .map_or_else(String::new, |n| n.to_string_lossy().into_owned());
    let tracker = options.tracker.clone().or_else(|| found.tracker()).ok_or(
        "can't tell where this project's tickets are from its origin remote: rerun with --tracker github|gitlab|other. For a local folder or Jira, run the setup-workflow skill",
    )?;
    let checks = options.checks.clone().or_else(|| found.checks()).ok_or(
        "can't find the command that runs this project's checks: rerun with --checks <command>",
    )?;
    Ok(json!({
        "version": 1,
        "committed": !options.private,
        "tracker": { "kind": tracker },
        "checks": checks,
        "docs": { "glossary": found.glossary(), "adr": found.adr() },
        "runData": options.run_data.clone().unwrap_or_else(|| format!("~/.jig/runs/{name}")),
        "verifySkill": found.verify_skill(&name),
    }))
}

fn write(path: &Path, text: &str) -> Result<(), String> {
    let failed = |e| format!("can't write {}: {e}", path.display());
    if let Some(folder) = path.parent() {
        fs::create_dir_all(folder).map_err(failed)?;
    }
    fs::File::create_new(path)
        .and_then(|mut file| file.write_all(text.as_bytes()))
        .map_err(failed)
}

fn next_steps(private: bool) -> String {
    let script = |name| format!("python3 {}", repo::script("setup-workflow", name));
    let hide = if private {
        format!("Hide them from git: {} exclude\n", script("settings.py"))
    } else {
        String::new()
    };
    format!(
        "{hide}Check them: {} check\nFor worktree setup, step additions and the verification skill, run /setup-workflow in a session.\n",
        script("settings.py")
    )
}

fn command(cwd: &Path, args: &[String]) -> Outcome {
    let options = Options::parse(args)?;
    let main = repo::main_checkout(cwd)
        .ok_or_else(|| format!("not a git repository: {}", cwd.display()))?;
    if let Some(path) = repo::settings_files(&main).first() {
        Settings::load(&main)?;
        return Ok(format!(
            "already set up: {} (nothing changed)\n",
            path.display()
        ));
    }
    let path = main.join(FILE);
    let text = format!("{:#}\n", settings(&main, &options)?);
    if options.dry {
        return Ok(format!("would write {}:\n{text}", path.display()));
    }
    write(&path, &text)?;
    Ok(format!(
        "wrote {}:\n{text}{}",
        path.display(),
        next_steps(options.private)
    ))
}
