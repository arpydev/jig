use super::diagram::{self, Branch};
use super::{in_file_name, ticket};
use crate::cli::{Command, Failure, Outcome};
use crate::repo::{helper, Settings, SKILLS_BESIDE_THE_CALLER};
use crate::runs::{self, lock, Locked};
use serde_json::{json, Value};
use std::fs::File;
use std::path::{Path, PathBuf};
use std::process::{self, Output, Stdio};

const FAILED: u8 = 1;
const NO_COMPARISON: u8 = 2;
const NOT_FOR_THE_CHECKS: [&str; 2] = [SKILLS_BESIDE_THE_CALLER, "JIG_SESSION_ID"];

pub const COMMAND: Command = Command {
    name: "checks",
    args: "<run> [<ticket>]",
    about: "Runs the project's checks in a ticket's worktree, or the integration worktree, and saves the exact tree that passed.",
    run,
};

pub struct Place<'a> {
    runs: &'a Path,
    run: &'a str,
    name: String,
    pub folder: PathBuf,
    setup: bool,
}

pub enum Checked {
    Skipped(String),
    Ran {
        passed: bool,
        tail: String,
        log: PathBuf,
        changed: bool,
    },
}

struct Ran {
    passed: bool,
    trees_that_failed: Vec<String>,
    tail: String,
}

fn run(cwd: &Path, args: &[String]) -> Outcome {
    let (run, id) = match args {
        [run] => (run, None),
        [run, id] => (run, Some(id.as_str())),
        _ => return Err(Failure::Usage),
    };
    let runs = Settings::load(cwd)?.runs()?;
    let place = Place::find(&runs, run, id)?;
    let (passed, out) = place.told(&place.check(&place.turn()?)?);
    let branch = Branch {
        folder: &place.folder,
        rev: "HEAD",
    };
    let problem = id.map_or(Ok(None), |id| {
        diagram::problem(&runs, run, Some(id), &branch)
    });
    let (code, message) = match problem {
        Ok(None) if passed => return Ok(out),
        Ok(problem) => (FAILED, problem.unwrap_or_default()),
        Err(why) => (NO_COMPARISON, why),
    };
    Err(Failure::Answered { code, out, message })
}

pub fn git(folder: &Path, args: &[&str]) -> Result<String, String> {
    let output = process::Command::new("git")
        .args(args)
        .current_dir(folder)
        .env("GIT_TERMINAL_PROMPT", "0")
        .stdin(Stdio::null())
        .output()
        .map_err(|e| format!("can't run git: {e}"))?;
    if output.status.success() {
        return Ok(said(&output.stdout));
    }
    let why = said(&output.stderr);
    Err(format!("git {} failed:\n{why}", args.join(" ")))
}

fn said(bytes: &[u8]) -> String {
    String::from_utf8_lossy(bytes).trim_end().to_string()
}

fn passed_trees(state: &mut Value) -> &mut Vec<Value> {
    if !state["passedTrees"].is_array() {
        state["passedTrees"] = json!([]);
    }
    state["passedTrees"]
        .as_array_mut()
        .expect("it was just made a list")
}

impl Place<'_> {
    pub fn find<'a>(runs: &'a Path, run: &'a str, id: Option<&str>) -> Result<Place<'a>, String> {
        let state = runs::spec(runs, run)?;
        let (name, folder, setup) = match id {
            None => ("integration".to_string(), &state["worktree"], true),
            Some(id) => {
                let ticket = ticket(&state, run, id)?;
                let made_by_it = state["bootstrap"] == id && ticket["status"] != "merged";
                (in_file_name(id), &ticket["worktree"], !made_by_it)
            }
        };
        let folder = folder.as_str().ok_or_else(|| match id {
            Some(id) => format!("ticket {id} has no worktree yet"),
            None => "the run has no integration worktree".to_string(),
        })?;
        Ok(Place {
            runs,
            run,
            name,
            folder: PathBuf::from(folder),
            setup,
        })
    }

    pub fn turn(&self) -> Result<File, String> {
        lock(
            self.runs,
            &format!("{}-checks-{}.lock", self.run, self.name),
        )
    }

    fn told(&self, checked: &Checked) -> (bool, String) {
        let folder = self.folder.display();
        let (passed, tail, log, changed) = match checked {
            Checked::Skipped(tree) => {
                return (true, format!("checks skipped: tree {tree:.7} already passed them in this run\n\nchecks passed in {folder}\n"));
            }
            Checked::Ran {
                passed,
                tail,
                log,
                changed,
            } => (*passed, tail, log.display(), *changed),
        };
        let word = if passed { "passed" } else { "FAILED" };
        let note = if changed {
            "The worktree changed while they ran, so no tree is saved as passed.\n"
        } else {
            ""
        };
        let out = format!("{tail}\n\nchecks {word} in {folder}; full output in {log}\n{note}");
        (passed, out)
    }

    pub fn check(&self, turn: &File) -> Result<Checked, String> {
        if !self.folder.is_dir() {
            return Err(format!("no worktree at {}", self.folder.display()));
        }
        let tree = self.clean_tree()?;
        if let Some(tree) = &tree {
            if self.already_passed(tree)? {
                return Ok(Checked::Skipped(tree.clone()));
            }
        }
        let log = self
            .runs
            .join(format!("{}-checks-{}.log", self.run, self.name));
        let ran = self.run_them(turn, &log)?;
        let changed = ran.passed && tree.is_some() && !self.still_at(tree.as_deref())?;
        self.save(&ran, tree.filter(|_| !changed))?;
        Ok(Checked::Ran {
            passed: ran.passed,
            tail: ran.tail,
            log,
            changed,
        })
    }

    fn head_tree(&self) -> Result<String, String> {
        git(&self.folder, &["rev-parse", "HEAD^{tree}"])
    }

    fn clean_tree(&self) -> Result<Option<String>, String> {
        let clean = git(&self.folder, &["status", "--porcelain"])?.is_empty();
        clean.then(|| self.head_tree()).transpose()
    }

    fn still_at(&self, tree: Option<&str>) -> Result<bool, String> {
        let tracked = ["status", "--porcelain", "--untracked-files=no"];
        Ok(git(&self.folder, &tracked)?.is_empty() && tree == Some(&*self.head_tree()?))
    }

    fn already_passed(&self, tree: &str) -> Result<bool, String> {
        let mut held = Locked::open(self.runs, self.run)?;
        held.join()?;
        let trees = passed_trees(&mut held.state);
        let passed = trees.iter().any(|known| known == tree) && self.has_not_failed_since(tree)?;
        if !passed {
            trees.retain(|known| known != tree);
        }
        held.save_with_agents()?;
        Ok(passed)
    }

    fn has_not_failed_since(&self, tree: &str) -> Result<bool, String> {
        let output = checks_script()
            .args(["--still-passed", tree])
            .arg(&self.folder)
            .output()
            .map_err(|e| format!("can't run python3: {e}"))?;
        Ok(output.status.success())
    }

    fn run_them(&self, turn: &File, log: &Path) -> Result<Ran, String> {
        let held_until_it_exits = turn
            .try_clone()
            .map_err(|e| format!("can't share the checks' lock: {e}"))?;
        let mut command = checks_script();
        command.arg("--for-run").arg(log).arg(&self.folder);
        if !self.setup {
            command.arg("--no-setup");
        }
        let output = command
            .stdin(Stdio::from(held_until_it_exits))
            .output()
            .map_err(|e| format!("can't run python3: {e}"))?;
        read(&output).ok_or_else(|| {
            let why = Some(said(&output.stderr)).filter(|why| !why.is_empty());
            let why = why.unwrap_or_else(|| output.status.to_string());
            format!("the checks couldn't run: {why}")
        })
    }

    fn save(&self, ran: &Ran, passed: Option<String>) -> Result<(), String> {
        let mut held = Locked::open(self.runs, self.run)?;
        held.join()?;
        let trees = passed_trees(&mut held.state);
        trees.retain(|tree| !ran.trees_that_failed.iter().any(|failed| tree == failed));
        if let Some(tree) = passed.filter(|_| ran.passed) {
            if !trees.iter().any(|known| *known == tree) {
                trees.push(json!(tree));
            }
        }
        held.save_with_agents()
    }
}

fn checks_script() -> process::Command {
    let mut command = process::Command::new("python3");
    command.arg(helper("setup-workflow", "scripts/checks.py"));
    for name in NOT_FOR_THE_CHECKS {
        command.env_remove(name);
    }
    command
}

fn read(output: &Output) -> Option<Ran> {
    let answer: Value = output
        .status
        .success()
        .then(|| serde_json::from_slice(&output.stdout).ok())??;
    let trees = answer["trees"].as_array()?.iter();
    Some(Ran {
        passed: answer["code"].as_i64()? == 0,
        trees_that_failed: trees
            .filter(|ran| ran[1] != 0)
            .filter_map(|ran| ran[0].as_str().map(ToString::to_string))
            .collect(),
        tail: answer["tail"].as_str()?.to_string(),
    })
}
