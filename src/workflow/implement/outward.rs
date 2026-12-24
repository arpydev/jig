use super::Ticket;
use crate::policy::asked_about;
use crate::repo::quote;
use crate::transition::pull_request;
use serde_json::Value;
use std::path::Path;
use std::process::{Command, Stdio};

fn git(folder: &Path, args: &[&str]) -> Result<String, String> {
    let output = Command::new("git")
        .arg("-C")
        .arg(folder)
        .args(args)
        .env("GIT_TERMINAL_PROMPT", "0")
        .stdin(Stdio::null())
        .output()
        .map_err(|e| e.to_string())?;
    if output.status.success() {
        return Ok(String::from_utf8_lossy(&output.stdout).trim().to_string());
    }
    Err(String::from_utf8_lossy(&output.stderr).trim().to_string())
}

fn needs_push(folder: &Path, branch: &str) -> Result<bool, String> {
    let unread = |why: String| {
        format!("The remote couldn't be read, so what already went out is unknown. Push nothing until it can be: {why}")
    };
    let on_remote = format!("refs/heads/{branch}");
    let found = git(folder, &["ls-remote", "origin", &on_remote]).map_err(unread)?;
    let Some(there) = found.split_whitespace().next() else {
        return Ok(true);
    };
    if git(folder, &["rev-parse", "HEAD"])? == there {
        return Ok(false);
    }
    git(folder, &["merge-base", "--is-ancestor", there, "HEAD"])
        .map(|_| true)
        .map_err(|_| format!("Branch {branch} on the remote has commits this one doesn't. Push nothing until the developer has looked at them."))
}

impl Ticket<'_> {
    pub fn pr_body(&self) -> String {
        let runs = self.run.workflow.settings.runs().unwrap_or_default();
        let body = runs.join(format!("{}-pr-body.md", self.run.name));
        quote(&body.to_string_lossy())
    }

    fn to_send(&self, folder: &Path, branch: &str) -> Result<Vec<String>, String> {
        let mut left = Vec::new();
        if needs_push(folder, branch)? {
            let folder = folder.to_string_lossy();
            if !asked_about(&folder) {
                return Err(format!("The worktree's path has `;`, `|`, `&&` or a line break in it, and the guard that asks before a push doesn't recognise one from there. The developer pushes {branch} from a terminal, in {folder}."));
            }
            let folder = quote(&folder);
            left.push(format!(
                "`git -C {folder} push -u origin {}`",
                quote(branch)
            ));
        }
        let found = pull_request(folder, self.run.name)?;
        if !["OPEN", "MERGED"].contains(&found.as_str()) {
            left.push(format!(
                "`gh pr create --head {} --title '<title>' --body-file {}`",
                quote(branch),
                self.pr_body()
            ));
        }
        Ok(left)
    }

    pub fn outward(&self, state: &Value) -> String {
        let Some(branch) = state["owner"]["branch"].as_str() else {
            return "The run has no branch, so there is nothing to push.".to_string();
        };
        match self.to_send(&self.folder(state), branch) {
            Err(problem) => problem,
            Ok(left) if left.is_empty() => {
                format!("Branch {branch} is pushed and its pull request is open: send neither again.")
            }
            Ok(left) => format!(
                "Once no finding is left to fix and the developer says to send the work out, run what is left, each as a command on its own: {}.",
                left.join(", then ")
            ),
        }
    }
}
