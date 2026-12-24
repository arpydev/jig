use super::HostRules;
use crate::repo::{script, skill_file};
use crate::runs::stage_of;
use serde_json::Value;
use std::path::Path;

pub fn read_now(phase: &str) -> String {
    let reference = |name: &str| skill_file("implement", name).display().to_string();
    match phase {
        "grill" => "the grilling skill (call the Skill tool with `grilling`)".to_string(),
        "deploy" => format!("the deploy row of {}", reference("SKILL.md")),
        "retro" => "the retro skill's steps".to_string(),
        _ => reference(&format!("references/{phase}.md")),
    }
}

pub struct Brief<'a> {
    pub rules: &'a HostRules,
    pub state: &'a Value,
    pub ticket: &'a str,
    pub phase: &'a str,
    pub handoff: &'a Path,
    pub oversized: bool,
}

impl Brief<'_> {
    fn place(&self) -> String {
        let owner = &self.state["owner"];
        match (owner["branch"].as_str(), owner["worktree"].as_str()) {
            (Some(branch), Some(worktree)) => format!("branch {branch} in worktree {worktree}"),
            _ => "no branch recorded yet (main checkout)".to_string(),
        }
    }

    pub fn text(&self) -> String {
        let (ticket, phase) = (self.ticket, self.phase);
        let owner = &self.state["owner"];
        let host = self.state["next_host"].as_str().or(owner["host"].as_str());
        let host = host.unwrap_or(self.rules.usual);
        let usual = host == self.rules.usual;
        let place = if usual {
            "a new app worktree (`start` moves the run there)"
        } else {
            owner["worktree"].as_str().unwrap_or("the repository")
        };
        let session = if usual {
            let model = (self.rules.model)(stage_of(phase));
            format!("\ncontext: fresh, model: {model}")
        } else {
            String::new()
        };
        format!(
            "Continue implement for {ticket} at the {phase} phase. Run `python3 {} start {ticket}{}` in {place}: it prints the criteria, plan, work done and phase reference, with the decisions and open questions from {}. Next host: {host}; {}.{session}",
            script("implement", "stage.py"),
            if self.oversized { " --oversized" } else { "" },
            self.handoff.display(),
            self.place()
        )
    }

    pub fn to_offer(&self) -> String {
        format!(
            "Handoff OK. Offer the fresh session with this brief (a fresh context, never a fork or an old session):\n{}\nThe stage-guard hook now blocks every other tool in this session.\n",
            self.text()
        )
    }
}
