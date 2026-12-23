use serde_json::{json, Value};
use std::fs::File;
use std::path::Path;
use std::process::{Command, Output, Stdio};

const LISTED_CHANGES: usize = 10;

#[derive(Debug, Clone)]
pub struct Record {
    pub from: String,
    pub onto: String,
    pub tree: String,
    pub message: String,
    pub commit: Option<String>,
    pub approved_by: String,
    pub replanned: bool,
}

pub enum Found {
    Nothing,
    Staged,
    Committed(String),
    Edited(String),
    Other(String),
}

pub enum Squash {
    Tree(String),
    Conflict(Vec<String>),
}

pub struct Integration<'a> {
    pub folder: &'a Path,
    pub branch: &'a str,
    pub lock_held_until_git_exits: &'a File,
}

impl Record {
    pub fn read(saved: &Value) -> Option<Record> {
        let field = |key: &str| saved[key].as_str().map(ToString::to_string);
        Some(Record {
            from: field("from")?,
            onto: field("onto")?,
            tree: field("tree")?,
            message: field("message")?,
            commit: field("commit"),
            approved_by: field("approvedBy")?,
            replanned: saved["replanned"] == true,
        })
    }

    pub fn saved(&self) -> Value {
        json!({
            "from": self.from,
            "onto": self.onto,
            "tree": self.tree,
            "message": self.message,
            "commit": self.commit,
            "approvedBy": self.approved_by,
            "replanned": self.replanned,
        })
    }

    pub fn left_at(&self) -> &str {
        self.commit.as_ref().unwrap_or(&self.onto)
    }
}

fn said(bytes: &[u8]) -> String {
    String::from_utf8_lossy(bytes).trim_end().to_string()
}

fn listed(changes: &str) -> String {
    let lines: Vec<&str> = changes.lines().collect();
    let shown = lines[..lines.len().min(LISTED_CHANGES)].join("\n");
    match lines.len().saturating_sub(LISTED_CHANGES) {
        0 => shown,
        more => format!("{shown}\nand {more} more"),
    }
}

fn words(message: &str) -> String {
    message.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn paths(output: &Output) -> Vec<String> {
    let all = String::from_utf8_lossy(&output.stdout);
    let paths = all.split('\0').filter(|path| !path.is_empty());
    paths.map(ToString::to_string).collect()
}

impl Integration<'_> {
    fn output(&self, args: &[&str]) -> Result<Output, String> {
        let lock = self
            .lock_held_until_git_exits
            .try_clone()
            .map_err(|e| format!("can't share the worktree's lock with git: {e}"))?;
        Command::new("git")
            .args(args)
            .current_dir(self.folder)
            .stdin(Stdio::from(lock))
            .output()
            .map_err(|e| format!("can't run git: {e}"))
    }

    fn git(&self, args: &[&str]) -> Result<String, String> {
        let output = self.output(args)?;
        if output.status.success() {
            return Ok(said(&output.stdout));
        }
        Err(format!(
            "git {} failed:\n{}",
            args.join(" "),
            said(&output.stderr)
        ))
    }

    pub fn tip(&self, branch: &str) -> Result<String, String> {
        let name = format!("refs/heads/{branch}^{{commit}}");
        self.git(&["rev-parse", "--verify", "--quiet", &name])
            .map_err(|_| format!("branch {branch} doesn't exist"))
    }

    fn on_another_branch(&self) -> Result<Option<String>, String> {
        let on = said(
            &self
                .output(&["symbolic-ref", "--short", "-q", "HEAD"])?
                .stdout,
        );
        let folder = self.folder.display();
        let on = match on.as_str() {
            same if same == self.branch => return Ok(None),
            "" => "no branch",
            other => other,
        };
        Ok(Some(format!(
            "the integration worktree {folder} is on {on}, not {}",
            self.branch
        )))
    }

    pub fn clean_head(&self) -> Result<String, String> {
        if let Some(elsewhere) = self.on_another_branch()? {
            return Err(elsewhere);
        }
        if self.git(&["status", "--porcelain"])?.is_empty() {
            return self.git(&["rev-parse", "HEAD"]);
        }
        Err(format!(
            "the integration worktree {} has uncommitted changes; clean it before merging",
            self.folder.display()
        ))
    }

    pub fn squash(&self, onto: &str, from: &str) -> Result<Option<Squash>, String> {
        let args = ["merge-tree", "--write-tree", "--name-only", "--no-messages"];
        let output = self.output(&[&args[..], &["-z", onto, from]].concat())?;
        let mut found = paths(&output);
        match output.status.code() {
            Some(0 | 1) if found.is_empty() => Err("git merge-tree gave no tree".to_string()),
            Some(0) => {
                let tree = found.remove(0);
                let same = self.git(&["rev-parse", &format!("{onto}^{{tree}}")])? == tree;
                Ok((!same).then_some(Squash::Tree(tree)))
            }
            Some(1) => Ok(Some(Squash::Conflict(found.split_off(1)))),
            _ => Err(format!(
                "git merge-tree failed (merging needs Git 2.38 or newer):\n{}",
                said(&output.stderr)
            )),
        }
    }

    pub fn commit(&self, record: &Record) -> Result<String, String> {
        self.git(&["read-tree", "-m", "-u", &record.onto, &record.tree])?;
        self.git(&["commit", "-q", "-m", &record.message])?;
        self.git(&["rev-parse", "HEAD"])
    }

    pub fn find(&self, record: &Record) -> Result<Found, String> {
        if !self.folder.is_dir() {
            return Err(format!("no worktree at {}", self.folder.display()));
        }
        if let Some(elsewhere) = self.on_another_branch()? {
            return Ok(Found::Other(elsewhere));
        }
        let head = self.git(&["rev-parse", "HEAD"])?;
        let changes = self.tracked_changes()?;
        let clean = changes.is_empty();
        if head == record.onto && (clean || self.is_staged(record)?) {
            return Ok(if clean { Found::Nothing } else { Found::Staged });
        }
        if head != record.onto && !self.is_its_commit(&head, record)? {
            let subject = self.git(&["log", "-1", "--format=%s", &head])?;
            return Ok(Found::Other(format!(
                "{} is at {head:.7} \"{subject}\", not {:.7}",
                self.branch,
                record.left_at()
            )));
        }
        Ok(if clean {
            Found::Committed(head)
        } else {
            Found::Edited(format!(
                "the integration worktree {} has changes:\n{}",
                self.folder.display(),
                listed(&changes)
            ))
        })
    }

    fn is_staged(&self, record: &Record) -> Result<bool, String> {
        let unstaged = self.output(&["diff", "--quiet"])?;
        let index = self.output(&["write-tree"])?;
        Ok(unstaged.status.success() && said(&index.stdout) == record.tree)
    }

    fn is_its_commit(&self, head: &str, record: &Record) -> Result<bool, String> {
        if let Some(commit) = &record.commit {
            return Ok(head == commit);
        }
        let made = self.git(&["log", "-1", "--format=%P%n%T", head])?;
        let message = self.git(&["log", "-1", "--format=%B", head])?;
        Ok(made == format!("{}\n{}", record.onto, record.tree)
            && words(&message).contains(&words(&record.message)))
    }

    pub fn unstage(&self, record: &Record) -> Result<(), String> {
        self.git(&["read-tree", "-m", "-u", &record.tree, &record.onto])
            .map(drop)
    }

    fn tracked_changes(&self) -> Result<String, String> {
        self.git(&["status", "--porcelain", "--untracked-files=no"])
    }

    pub fn stash(&self, name: &str) -> Result<(), String> {
        self.git(&["stash", "push", "-q", "-m", name])?;
        if self.tracked_changes()?.is_empty() {
            return Ok(());
        }
        Err(
            "changes are still there after `git stash`; `git stash list` shows what it took"
                .to_string(),
        )
    }

    pub fn undo(&self, record: &Record) -> Result<(), String> {
        let keeping_other_files = [
            "-c",
            "core.hooksPath=/dev/null",
            "checkout",
            "-q",
            "--no-overwrite-ignore",
            "-B",
        ];
        self.git(&[&keeping_other_files[..], &[self.branch, &record.onto]].concat())
            .map(drop)
    }
}
