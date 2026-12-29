use super::texts::jig;
use super::Ticket;
use crate::policy::asked_about;
use crate::repo::quote;
use crate::transition::{
    body_contains, git, published_pr, pull_request, review_disclosures, PullRequest,
};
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

fn has_unmerged_commits(folder: &Path, branch: &str, merged: &PullRequest) -> bool {
    let name = format!("refs/heads/{branch}");
    let exists = git(folder, &["rev-parse", "--verify", "--quiet", &name]).is_ok();
    exists
        && git(
            folder,
            &["merge-base", "--is-ancestor", &name, &merged.head],
        )
        .is_err()
}

impl Ticket<'_> {
    pub fn pr_body(&self) -> String {
        let runs = self.run.workflow.settings.runs().unwrap_or_default();
        let body = runs.join(format!("{}-pr-body.md", self.run.name));
        quote(&body.to_string_lossy())
    }

    fn description_update(
        &self,
        folder: &Path,
        branch: &str,
        state: Option<&Value>,
    ) -> Result<Option<String>, String> {
        let Some(state) = state else {
            return Ok(None);
        };
        let ticket = &self.run.name;
        let runs = self.run.workflow.settings.runs()?;
        let Some(lines) = review_disclosures(&runs, ticket, state)? else {
            return Ok(None);
        };
        let pr = published_pr(folder, ticket, Some(branch))?
            .filter(|pr| matches!(pr.state.as_str(), "OPEN" | "MERGED"))
            .ok_or("couldn't confirm the pull request description")?;
        Ok((!body_contains(&pr.body, &lines))
            .then(|| format!(
                "preserve any edits from the PR in the saved body, run `jig triage {ticket}`, and then run `gh pr edit {} --body-file {}`",
                pr.number, self.pr_body()
            )))
    }

    fn to_send(
        &self,
        folder: &Path,
        branch: &str,
        state: Option<&Value>,
    ) -> Result<Vec<String>, String> {
        let found = pull_request(folder, self.run.name, Some(branch));
        let found = found.map_err(|why| unread("pull request", &why))?;
        if let Some(merged) = found.as_ref().filter(|found| found.is(&["MERGED"])) {
            if has_unmerged_commits(folder, branch, merged) {
                return Err(format!("The pull request for branch {branch} is merged, and the branch has commits it lacks. Push nothing and open nothing: tell the developer, who decides what happens to them."));
            }
            return match self.description_update(folder, branch, state)? {
                Some(update) => Ok(vec![update]),
                None => Err(format!(
                    "The pull request for branch {branch} is merged: send nothing again."
                )),
            };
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
            left.extend(self.description_update(folder, branch, state)?);
        } else {
            if let Some(state) = state {
                let runs = self.run.workflow.settings.runs()?;
                review_disclosures(&runs, self.run.name, state)?;
            }
            left.push(format!(
                "`gh pr create --head {} --title '<title>' --body-file {}`",
                quote(branch),
                self.pr_body()
            ));
        }
        Ok(left)
    }

    pub fn outward(&self, state: &Value, reviewed: bool) -> String {
        let Some(branch) = state["owner"]["branch"].as_str() else {
            return "The run has no branch, so there is nothing to push.".to_string();
        };
        match self.to_send(&self.folder(state), branch, reviewed.then_some(state)) {
            Err(problem) => problem,
            Ok(left) if left.is_empty() => {
                format!("Branch {branch} is pushed and its pull request is open: send neither again.")
            }
            Ok(left) => format!(
                "{}Once triage passes and the developer says to send the work out, run what is left, each as a command on its own: {}.",
                self.unsaved_proof(state),
                left.join(", then ")
            ),
        }
    }

    fn unsaved_proof(&self, state: &Value) -> String {
        if !state["proof"].is_null() {
            return String::new();
        }
        let (jig, name) = (jig(), self.run.name);
        format!("The pull request is refused until what verify ran is saved: once verify passes, the verify stage runs `{jig} advance {name} retro`, which then stops for the open pull request. From a session whose stage is over, ask for that with `{jig} implement {name} --say '<that command>'`. ")
    }
}
