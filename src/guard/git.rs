use super::{project, Fault, Verdict};
use crate::policy::git::{self, Moves};
use crate::policy::{Call, Denial, Step};
use crate::repo::{expand_user, script};
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

const PASSED: &str = "workflow-checks-passed";
const FAILED: &str = "workflow-checks-failed";
const BASES: [&str; 4] = ["origin/main", "main", "origin/master", "master"];
const SHOWN: usize = 8;

enum Answer {
    Deny(Denial),
    Ask(String),
}

fn run_git(folder: &Path, args: &[&str]) -> Result<(bool, String), Fault> {
    let output = Command::new("git")
        .arg("-C")
        .arg(folder)
        .args(args)
        .output()
        .map_err(|_| Fault::new("IoError", "run-git"))?;
    let said = String::from_utf8_lossy(&output.stdout).into_owned();
    Ok((output.status.success(), said))
}

fn lines(folder: &Path, args: &[&str]) -> Result<Option<Vec<String>>, Fault> {
    let (ran, said) = run_git(folder, args)?;
    let split = || said.lines().map(str::to_string).collect();
    Ok(ran.then(split))
}

fn main_checkout(folder: &Path) -> Result<bool, Fault> {
    let asked = [
        "rev-parse",
        "--path-format=absolute",
        "--git-dir",
        "--git-common-dir",
    ];
    let found = lines(folder, &asked)?.unwrap_or_default();
    Ok(matches!(&found[..], [dir, common, ..] if !dir.is_empty() && dir == common))
}

fn default_branch(folder: &Path) -> Result<String, Fault> {
    let head = lines(
        folder,
        &["symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"],
    )?;
    if let Some(name) = head.unwrap_or_default().first() {
        return Ok(name.rsplit('/').next().unwrap_or_default().to_string());
    }
    for name in ["main", "master"] {
        let local = format!("refs/heads/{name}");
        if lines(folder, &["rev-parse", "--verify", "--quiet", &local])?.is_some() {
            return Ok(name.to_string());
        }
    }
    Ok("main".to_string())
}

fn through(folder: &Path, named: &[&str]) -> PathBuf {
    named.iter().fold(folder.to_path_buf(), |folder, name| {
        folder.join(expand_user(name))
    })
}

fn branch_question(command: &str, folder: &Path) -> Result<Option<String>, Fault> {
    let folder = through(folder, &git::branch_folders(command));
    let moves = match git::moves_to(command) {
        Some(Moves::New) => true,
        Some(Moves::To(branch)) => branch != default_branch(&folder)?,
        None => false,
    };
    let asks = moves && main_checkout(&folder)?;
    Ok(asks.then(|| "Repos rest at their default branch: cut a branch in a new worktree (`git worktree add <path> -b <branch> --no-track <base>`), not in the main checkout. Approve only if the developer asked for it here.".to_string()))
}

fn trees(folder: &Path, name: &str) -> Result<Vec<String>, Fault> {
    let asked = ["rev-parse", "--path-format=absolute", "--git-path", name];
    let (_, path) = run_git(folder, &asked)?;
    let text = fs::read_to_string(path.trim()).unwrap_or_default();
    Ok(text.split_whitespace().map(str::to_string).collect())
}

fn head_tree(folder: &Path) -> Result<Option<String>, Fault> {
    let (_, said) = run_git(folder, &["rev-parse", "HEAD^{tree}"])?;
    let head = said.trim();
    Ok((!head.is_empty()).then(|| head.to_string()))
}

fn changed(folder: &Path, range: &[&str]) -> Result<Option<Vec<String>>, Fault> {
    let args = [&["diff", "--name-only"], range].concat();
    let found = lines(folder, &args)?;
    Ok(found.map(|paths| paths.into_iter().filter(|p| !p.is_empty()).collect()))
}

fn branch_paths(folder: &Path) -> Result<Vec<String>, Fault> {
    for base in BASES {
        if let Some(paths) = changed(folder, &[&format!("{base}...HEAD")])? {
            return Ok(paths);
        }
    }
    Ok(Vec::new())
}

fn untested(folder: &Path, head: &str, passed: Option<&String>) -> Result<Answer, Fault> {
    let short: String = head.chars().take(7).collect();
    let checks = format!("python3 {}", script("setup-workflow", "checks.py"));
    let deny = |reason| {
        Ok(Answer::Deny(Denial {
            rule: Some("untested-push"),
            reason,
        }))
    };
    if trees(folder, FAILED)?.iter().any(|tree| tree == head) {
        return deny(format!("HEAD's tree {short} failed this repository's checks when they last ran on it (perhaps without an untracked file it needs). Fix it, run `{checks}` again, then push."));
    }
    let differing = match passed {
        Some(passed) => changed(folder, &[passed, head])?.unwrap_or_default(),
        None => Vec::new(),
    };
    let ours = branch_paths(folder)?;
    if !differing.is_empty() && !ours.is_empty() && !differing.iter().any(|p| ours.contains(p)) {
        let listed = differing[..differing.len().min(SHOWN)].join(", ");
        return Ok(Answer::Ask(format!("HEAD's tree {short} differs from the tree that passed the checks only in files this branch doesn't change ({listed}), such as local files left out of the commit. Approve if those don't affect what is pushed.")));
    }
    deny(format!("HEAD's tree {short} hasn't passed this repository's checks. Run `{checks}` in the repository (it runs the `checks` setting and records the tree), commit anything it makes you change, then push."))
}

fn has_checks(values: &Value) -> bool {
    match &values["checks"] {
        Value::Null => false,
        Value::Bool(set) => *set,
        Value::String(text) => !text.is_empty(),
        Value::Array(all) => !all.is_empty(),
        Value::Object(all) => !all.is_empty(),
        Value::Number(number) => number.as_f64() != Some(0.0),
    }
}

fn untested_push(
    command: &str,
    folder: &Path,
    warnings: &mut Vec<String>,
) -> Result<Option<Answer>, Fault> {
    if git::pushes_nothing_new(command) {
        return Ok(None);
    }
    let folder = through(folder, &git::push_folders(command));
    let found = project(&folder)?;
    warnings.extend(found.warning);
    if !found.settings.is_some_and(|s| has_checks(&s.values)) {
        return Ok(None);
    }
    let Some(head) = head_tree(&folder)? else {
        return Ok(None);
    };
    let passed = trees(&folder, PASSED)?;
    if passed.contains(&head) {
        return Ok(None);
    }
    untested(&folder, &head, passed.first()).map(Some)
}

fn push(
    command: &str,
    folder: &Path,
    committed: bool,
    warnings: &mut Vec<String>,
) -> Result<Option<Answer>, Fault> {
    if !git::is_push(command) {
        return Ok(None);
    }
    if let Some(denial) = git::force_push_denial(command) {
        return Ok(Some(Answer::Deny(denial)));
    }
    let mut found = untested_push(command, folder, warnings)?;
    if committed {
        if let Some(Answer::Deny(Denial { reason, .. }) | Answer::Ask(reason)) = &mut found {
            reason.push_str(" This check reads HEAD before the command runs: commit in one call, then push in the next.");
        }
    }
    Ok(found)
}

fn answer(
    command: &str,
    folder: &Path,
    committed: bool,
    warnings: &mut Vec<String>,
) -> Result<Option<Answer>, Fault> {
    if let Some(found) = push(command, folder, committed, warnings)? {
        return Ok(Some(found));
    }
    let asked = match git::merge_question(command) {
        Some(question) => Some(question.to_string()),
        None => branch_question(command, folder)?,
    };
    let asked = asked.or_else(|| git::pull_question(command).map(str::to_string));
    Ok(asked.map(Answer::Ask))
}

fn strictest(
    step: &Step,
    committed: bool,
    warnings: &mut Vec<String>,
) -> Result<Option<Answer>, Fault> {
    let mut asked = None;
    let mut denied = None;
    for (command, folder) in &step.readings {
        match answer(command, folder, committed, warnings)? {
            Some(Answer::Deny(denial)) => denied = denied.or(Some(Answer::Deny(denial))),
            Some(found) => asked = asked.or(Some(found)),
            None => {}
        }
    }
    Ok(denied.or(asked))
}

pub fn verdict(call: &Call) -> Result<Verdict, Fault> {
    let mut warnings = Vec::new();
    let mut committed = false;
    let mut verdict = Verdict::default();
    for step in &call.steps {
        match strictest(step, committed, &mut warnings)? {
            Some(Answer::Deny(denial)) => verdict.denials.push(denial),
            Some(Answer::Ask(question)) => verdict.ask = Some(question),
            None => {
                committed |= step.readings.iter().any(|(text, _)| git::commits(text));
                continue;
            }
        }
        break;
    }
    warnings.dedup();
    verdict.warning = (!warnings.is_empty()).then(|| warnings.join("\n"));
    Ok(verdict)
}
