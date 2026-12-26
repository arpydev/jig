mod answer;
mod config;
mod process;

use crate::cli::{Command, Failure, Outcome};
use answer::{Answer, Verdict};
use std::fmt::Write as _;
use std::path::Path;

pub use process::kill_group;

const FAILED: u8 = 1;
const NEEDS_DEVELOPER: u8 = 3;
const NO_ANSWER: u8 = 4;

pub const COMMAND: Command = Command {
    name: "check",
    args: "<name>",
    about: "Runs one of your packs' checks on this worktree. Exits 0 only when it passes.",
    run,
};

struct Checked {
    answer: Result<Answer, String>,
    diagnostics: String,
}

fn worktree(cwd: &Path) -> &Path {
    cwd.ancestors()
        .find(|folder| folder.join(".git").exists())
        .unwrap_or(cwd)
}

fn check(cwd: &Path, name: &str) -> Checked {
    let found = match config::find(cwd, name) {
        Ok(found) => found,
        Err(why) => {
            return Checked {
                answer: Err(why),
                diagnostics: String::new(),
            }
        }
    };
    let mut command = std::process::Command::new(&found.command[0]);
    command.args(&found.command[1..]).current_dir(worktree(cwd));
    let ended = process::run(&mut command, &answer::request(name), found.timeout);
    Checked {
        answer: ended.output.and_then(|output| Answer::read(&output)),
        diagnostics: ended.diagnostics,
    }
}

fn describe(name: &str, checked: &Checked) -> String {
    let mut out = String::new();
    match &checked.answer {
        Ok(answer) => {
            let _ = writeln!(out, "{name}: {}: {}", answer.verdict.name(), answer.summary);
            for detail in &answer.details {
                let _ = writeln!(out, "- {detail}");
            }
        }
        Err(why) => {
            let _ = writeln!(out, "{name}: not passed: {why}");
        }
    }
    let diagnostics = checked.diagnostics.trim_end();
    if !diagnostics.is_empty() {
        let _ = writeln!(out, "Diagnostics:\n{diagnostics}");
    }
    out
}

fn run(cwd: &Path, args: &[String]) -> Outcome {
    let [name] = args else {
        return Err(Failure::Usage);
    };
    if name.is_empty() || name.starts_with('-') {
        return Err(Failure::Usage);
    }
    let checked = check(cwd, name);
    let text = describe(name, &checked);
    let code = match checked.answer.map(|answer| answer.verdict) {
        Ok(Verdict::Pass) => return Ok(text),
        Ok(Verdict::Fail) => FAILED,
        Ok(Verdict::NeedsDeveloper) => NEEDS_DEVELOPER,
        Err(_) => NO_ANSWER,
    };
    Err(Failure::Stopped(code, text.trim_end().to_string()))
}
