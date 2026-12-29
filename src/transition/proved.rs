use super::{git, pull_request};
use serde_json::{json, Value};
use std::collections::BTreeSet;
use std::path::Path;

const MAINS: [&str; 4] = ["origin/main", "origin/master", "main", "master"];
const READMES: [&str; 4] = ["README", "README.md", "README.rst", "README.txt"];

pub struct Proved<'a> {
    pub folder: &'a Path,
    pub ticket: &'a str,
    pub branch: Option<&'a str>,
}

fn resolve(folder: &Path, rev: &str) -> Option<String> {
    let commit = format!("{rev}^{{commit}}");
    git(folder, &["rev-parse", "--verify", "--quiet", &commit]).ok()
}

fn main_branch(folder: &Path) -> Option<String> {
    let origin = git(
        folder,
        &["symbolic-ref", "--short", "-q", "refs/remotes/origin/HEAD"],
    );
    origin
        .ok()
        .into_iter()
        .chain(MAINS.map(str::to_string))
        .find(|name| resolve(folder, name).is_some())
}

fn names(folder: &Path, from: &str, to: &str) -> Result<BTreeSet<String>, String> {
    let asked = ["diff", "--name-only", "--no-renames", "-z", from, to, "--"];
    let found = git(folder, &asked)?;
    Ok(found
        .split('\0')
        .filter(|name| !name.is_empty())
        .map(str::to_string)
        .collect())
}

fn is_prose(path: &str) -> bool {
    let name = path.rsplit('/').next().unwrap_or_default();
    path.starts_with("docs/") || READMES.contains(&name)
}

impl Proved<'_> {
    fn local(&self) -> Option<String> {
        let rev = self
            .branch
            .map_or("HEAD".to_string(), |branch| format!("refs/heads/{branch}"));
        resolve(self.folder, &rev)
    }

    fn tip(&self) -> Result<String, String> {
        if let Some(commit) = self.local() {
            return Ok(commit);
        }
        let pr = pull_request(self.folder, self.ticket, self.branch)?;
        pr.map(|pr| pr.head)
            .ok_or_else(|| "can't find the run's branch or its pull request".to_string())
    }

    fn base(&self, commit: &str) -> Result<String, String> {
        main_branch(self.folder).map_or(Ok(commit.to_string()), |main| {
            git(self.folder, &["merge-base", commit, &main])
        })
    }

    pub fn record(&self) -> Result<Value, String> {
        if self.branch.is_none() && self.local().is_none() {
            return Ok(json!({"commit": "", "base": ""}));
        }
        let commit = self.tip()?;
        Ok(json!({"commit": commit, "base": self.base(&commit)?}))
    }

    fn fork(&self, tip: &str, saved: &str) -> Result<String, String> {
        let Some(main) = main_branch(self.folder) else {
            return Ok(saved.to_string());
        };
        let merged = git(self.folder, &["merge-base", "--is-ancestor", tip, &main]).is_ok();
        if merged {
            return Ok(saved.to_string());
        }
        git(self.folder, &["merge-base", tip, &main])
    }

    pub fn changed(&self, proof: &Value) -> Result<Vec<String>, String> {
        let commit = proof["commit"].as_str().unwrap_or_default();
        let base = proof["base"].as_str().unwrap_or_default();
        if commit.is_empty() && self.branch.is_none() && self.local().is_none() {
            return Ok(Vec::new());
        }
        let tip = self.tip()?;
        let mut ours = names(self.folder, base, commit)?;
        ours.extend(names(self.folder, &self.fork(&tip, base)?, &tip)?);
        let differ = names(self.folder, commit, &tip)?;
        Ok(differ
            .into_iter()
            .filter(|path| ours.contains(path) && !is_prose(path))
            .collect())
    }

    pub fn problem(&self, proof: &Value) -> Result<Option<String>, String> {
        let again = format!(
            "Prove it again: `~/.jig/bin/jig advance {} verify`, run verify, then retry.",
            self.ticket
        );
        if proof.is_null() {
            return Ok(Some(format!(
                "verify hasn't been passed: there is no proof of what it ran. `~/.jig/bin/jig advance {} retro` from the verify phase records it.",
                self.ticket
            )));
        }
        let files = self
            .changed(proof)
            .map_err(|why| format!("{why}\n{again}"))?;
        Ok((!files.is_empty())
            .then(|| format!("code changed since verify: {}. {again}", files.join(", "))))
    }
}
