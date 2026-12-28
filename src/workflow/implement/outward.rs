use super::Ticket;
use crate::policy::asked_about;
use crate::repo::quote;
use crate::transition::{git, published_pr, pull_request, triage, PullRequest};
use serde_json::Value;
use std::path::Path;

fn unread(what: &str, why: &str) -> String {
    format!("The {what} couldn't be read, so what already went out is unknown. Push nothing and open no pull request until it can be: {why}")
}

fn needs_push(folder: &Path, branch: &str) -> Result<bool, String> {
    let name = format!("refs/heads/{branch}");
    let found = git(folder, &["ls-remote", "origin", &name]);
    let found = found.map_err(|why| unread("remote", &why))?;
    let Some(there) = found.split_whitespace().next() else {
        return Ok(true);
    };
    if git(folder, &["rev-parse", &name])? == there {
        return Ok(false);
    }
    git(folder, &["merge-base", "--is-ancestor", there, &name])
        .map(|_| true)
        .map_err(|_| format!("Branch {branch} on the remote has commits this one doesn't. Push nothing until the developer has looked at them."))
}

fn after_the_merge(folder: &Path, branch: &str, merged: &PullRequest) -> String {
    let name = format!("refs/heads/{branch}");
    let gone = git(folder, &["rev-parse", "--verify", "--quiet", &name]).is_err();
    let held = ["merge-base", "--is-ancestor", &name, &merged.head];
    if gone || git(folder, &held).is_ok() {
        return format!("The pull request for branch {branch} is merged: send nothing again.");
    }
    format!("The pull request for branch {branch} is merged, and the branch has commits it lacks. Push nothing and open nothing: tell the developer, who decides what happens to them.")
}

impl Ticket<'_> {
    pub fn pr_body(&self) -> String {
        let runs = self.run.workflow.settings.runs().unwrap_or_default();
        let body = runs.join(format!("{}-pr-body.md", self.run.name));
        quote(&body.to_string_lossy())
    }

    fn description_update(&self, folder: &Path, branch: &str) -> Result<Option<String>, String> {
        let ticket = &self.run.name;
        let runs = self.run.workflow.settings.runs()?;
        let lines = triage::disclosures(&runs, ticket)?;
        if lines.is_empty() {
            return Ok(None);
        }
        let pr = published_pr(folder, ticket, Some(branch))?
            .filter(|pr| pr.state == "OPEN")
            .ok_or("couldn't confirm the open pull request description")?;
        Ok((!triage::body_contains(&pr.body, &lines))
            .then(|| format!(
                "preserve any edits from the open PR in the saved body, run `jig triage {ticket}`, and then run `gh pr edit {} --body-file {}`",
                pr.number, self.pr_body()
            )))
    }

    fn to_send(&self, folder: &Path, branch: &str) -> Result<Vec<String>, String> {
        let found = pull_request(folder, self.run.name, Some(branch));
        let found = found.map_err(|why| unread("pull request", &why))?;
        if let Some(merged) = found.as_ref().filter(|found| found.is(&["MERGED"])) {
            return Err(after_the_merge(folder, branch, merged));
        }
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
        if found.is_some_and(|found| found.is(&["OPEN"])) {
            left.extend(self.description_update(folder, branch)?);
        } else {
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
