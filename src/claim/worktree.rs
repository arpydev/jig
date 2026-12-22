use std::fs::{self, File};
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};

const LOG_TAIL: usize = 2000;
const LISTED_CHANGES: usize = 10;

#[derive(Debug, Clone, PartialEq)]
pub struct Target {
    pub branch: String,
    pub path: PathBuf,
    pub commit: String,
}

#[derive(Debug, PartialEq)]
pub enum Found {
    Nothing,
    Branch,
    Worktree,
    Other(String),
}

struct Listed {
    path: PathBuf,
    head: String,
    branch: Option<String>,
}

pub struct Git<'a> {
    pub main: &'a Path,
    pub lock_held_until_git_exits: &'a File,
}

fn short(commit: &str) -> &str {
    commit.get(..7).unwrap_or(commit)
}

fn text(output: &Output) -> String {
    let all = [&output.stdout[..], &output.stderr[..]].concat();
    String::from_utf8_lossy(&all).trim().to_string()
}

fn first_lines(text: &str) -> String {
    let lines: Vec<&str> = text.lines().collect();
    let shown = lines[..lines.len().min(LISTED_CHANGES)].join("\n");
    match lines.len().saturating_sub(LISTED_CHANGES) {
        0 => shown,
        more => format!("{shown}\nand {more} more"),
    }
}

fn listed(porcelain: &str) -> Vec<Listed> {
    let entry = |block: &str| {
        let field = |key: &str| {
            block
                .split('\0')
                .find_map(|line| line.strip_prefix(key).map(ToString::to_string))
        };
        Some(Listed {
            path: PathBuf::from(field("worktree ")?),
            head: field("HEAD ").unwrap_or_default(),
            branch: field("branch refs/heads/"),
        })
    };
    porcelain.split("\0\0").filter_map(entry).collect()
}

fn same_path(a: &Path, b: &Path) -> bool {
    a == b || matches!((fs::canonicalize(a), fs::canonicalize(b)), (Ok(a), Ok(b)) if a == b)
}

impl Git<'_> {
    fn output(&self, cwd: &Path, args: &[&str]) -> Result<Output, String> {
        let lock = self
            .lock_held_until_git_exits
            .try_clone()
            .map_err(|e| format!("can't share the run lock with git: {e}"))?;
        Command::new("git")
            .args(args)
            .current_dir(cwd)
            .stdin(Stdio::from(lock))
            .output()
            .map_err(|e| format!("can't run git: {e}"))
    }

    fn run(&self, cwd: &Path, args: &[&str]) -> Result<String, String> {
        let output = self.output(cwd, args)?;
        if output.status.success() {
            return Ok(String::from_utf8_lossy(&output.stdout).into_owned());
        }
        Err(format!("git {} failed:\n{}", args.join(" "), text(&output)))
    }

    fn commit_of(&self, branch: &str) -> Result<Option<String>, String> {
        let name = format!("refs/heads/{branch}");
        let output = self.output(self.main, &["rev-parse", "--verify", "--quiet", &name])?;
        match output.status.code() {
            Some(0) => Ok(Some(text(&output))),
            Some(1) => Ok(None),
            _ => Err(format!("git can't look up {branch}:\n{}", text(&output))),
        }
    }

    pub fn tip(&self, branch: &str) -> Result<String, String> {
        self.commit_of(branch)?
            .ok_or_else(|| format!("the integration branch {branch} doesn't exist"))
    }

    pub fn find(&self, target: &Target) -> Result<Found, String> {
        let list = self.run(self.main, &["worktree", "list", "--porcelain", "-z"])?;
        let all = listed(&list);
        let here = all.iter().find(|w| same_path(&w.path, &target.path));
        let elsewhere = all
            .iter()
            .find(|w| w.branch.as_ref() == Some(&target.branch));
        let on_disk = fs::symlink_metadata(&target.path).is_ok();
        let path = target.path.display();
        Ok(match (here, on_disk, elsewhere) {
            (Some(worktree), true, _) => self.inspect(worktree, target)?,
            (Some(_), false, _) => Found::Other(format!(
                "git lists a worktree at {path}, but its folder is gone (`git worktree prune` clears it)"
            )),
            (None, true, _) => Found::Other(format!(
                "{path} exists and isn't a worktree of this repository"
            )),
            (None, false, Some(other)) => Found::Other(format!(
                "branch {} is checked out in {}",
                target.branch,
                other.path.display()
            )),
            (None, false, None) => self.find_branch(target)?,
        })
    }

    fn find_branch(&self, target: &Target) -> Result<Found, String> {
        Ok(match self.commit_of(&target.branch)? {
            None => Found::Nothing,
            Some(at) if at == target.commit => Found::Branch,
            Some(at) => Found::Other(format!(
                "branch {} is at {}, not {}",
                target.branch,
                short(&at),
                short(&target.commit)
            )),
        })
    }

    fn inspect(&self, worktree: &Listed, target: &Target) -> Result<Found, String> {
        let path = target.path.display();
        if worktree.branch.as_ref() != Some(&target.branch) {
            return Ok(Found::Other(format!(
                "the worktree at {path} is on {}, not {}",
                worktree.branch.as_deref().unwrap_or("no branch"),
                target.branch
            )));
        }
        if worktree.head != target.commit {
            return Ok(Found::Other(format!(
                "the worktree at {path} is at {}, not {}",
                short(&worktree.head),
                short(&target.commit)
            )));
        }
        let status = ["status", "--porcelain", "--untracked-files=normal"];
        let changed = self.run(&target.path, &status)?;
        if changed.is_empty() {
            return Ok(Found::Worktree);
        }
        Ok(Found::Other(format!(
            "the worktree at {path} has changes:\n{}",
            first_lines(&changed)
        )))
    }

    pub fn add(&self, target: &Target, new_branch: bool) -> Result<(), String> {
        let path = target.path.to_string_lossy();
        let args = if new_branch {
            vec!["-b", &target.branch, &path, &target.commit]
        } else {
            vec![&*path, &target.branch]
        };
        let args = [&["worktree", "add", "-q"][..], &args].concat();
        self.run(self.main, &args).map(drop)
    }
}

pub fn set_up(command: &str, main: &Path, worktree: &Path) -> Result<(), String> {
    let output = Command::new("/bin/sh")
        .args(["-c", command])
        .current_dir(worktree)
        .env("MAIN", main)
        .stdin(Stdio::inherit())
        .output()
        .map_err(|e| format!("can't run worktreeSetup: {e}"))?;
    if output.status.success() {
        return Ok(());
    }
    let said: Vec<char> = text(&output).chars().collect();
    let tail: String = said[said.len().saturating_sub(LOG_TAIL)..].iter().collect();
    Err(format!(
        "worktreeSetup failed in {}:\n{tail}",
        worktree.display()
    ))
}
