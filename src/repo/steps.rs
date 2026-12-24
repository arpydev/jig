use super::{expand_user, home, Settings};
use serde_json::Value;
use std::fs;
use std::path::PathBuf;

impl Settings {
    pub fn skill(&self, name: &str) -> Result<PathBuf, String> {
        let folders = [self.main.join(".claude"), home::claude_home()];
        folders
            .iter()
            .map(|folder| folder.join("skills").join(name).join("SKILL.md"))
            .find(|path| path.is_file())
            .and_then(|path| fs::canonicalize(path).ok())
            .ok_or_else(|| format!("skill not installed: {name}"))
    }

    pub fn has_worker(&self) -> Result<(), String> {
        let name = self.values["workerAgent"].as_str().unwrap_or("worker");
        let file = format!("{name}.md");
        let folders = [self.main.join(".claude"), home::claude_home()];
        if folders
            .iter()
            .any(|folder| folder.join("agents").join(&file).is_file())
        {
            return Ok(());
        }
        Err(format!(
            "agent not installed: {name}. Reviews and grading need it as a fresh agent, so nothing was started"
        ))
    }

    pub fn step_additions(&self, step: &str) -> Result<Vec<PathBuf>, String> {
        let additions = match &self.values["steps"][step] {
            Value::Null => return Ok(Vec::new()),
            Value::Array(additions) => additions,
            _ => {
                return Err(format!(
                    "steps.{step} in the project settings is not a list"
                ))
            }
        };
        additions
            .iter()
            .map(|addition| {
                let addition = addition.as_str().ok_or_else(|| {
                    format!("steps.{step} in the project settings has {addition}, not text")
                })?;
                if let Some(name) = addition.strip_prefix("skill:") {
                    return self.skill(name);
                }
                let path = self.main.join(expand_user(addition));
                if path.exists() {
                    return Ok(path);
                }
                Err(format!("steps.{step}: file not found: {addition}"))
            })
            .collect()
    }
}
