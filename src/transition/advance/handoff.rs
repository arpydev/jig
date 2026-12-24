use crate::brief;
use crate::repo::skill_file;
use crate::runs::{stage_of, PHASES};
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::UNIX_EPOCH;

const SAME_MOMENT: f64 = 1e-6;

pub struct Handoff<'a> {
    pub cwd: &'a Path,
    pub runs: &'a Path,
    pub ticket: &'a str,
    pub phase: &'a str,
    pub oversized: bool,
}

impl Handoff<'_> {
    pub fn path(&self) -> PathBuf {
        self.runs.join(format!("{}-handoff.md", self.ticket))
    }

    fn written(&self) -> Option<f64> {
        let at = fs::metadata(self.path()).ok()?.modified().ok()?;
        Some(at.duration_since(UNIX_EPOCH).ok()?.as_secs_f64())
    }

    pub fn problems(&self, state: &Value, last: Option<f64>) -> Vec<String> {
        let mut problems = brief::handoff_problems(self.runs, self.ticket);
        problems.extend(self.unrecorded(state));
        let Ok(text) = fs::read(self.path()) else {
            return problems;
        };
        let wanted = format!("next is {}", self.phase);
        let text = String::from_utf8_lossy(&text);
        if !text.lines().next().unwrap_or_default().contains(&wanted) {
            problems.push(format!("the first line must say '{wanted}'"));
        }
        let old = |last| self.written().is_none_or(|at| at <= last + SAME_MOMENT);
        if last.is_some_and(old) {
            problems.push("it is the last stage's handoff; overwrite it for this one".to_string());
        }
        problems
    }

    fn unrecorded(&self, state: &Value) -> Vec<String> {
        let parts = brief::parts(self.cwd, self.ticket, self.phase, self.oversized);
        let parts = match parts {
            Ok(parts) => parts,
            Err(why) => return vec![why],
        };
        let ticket = self.ticket;
        let plan = self.runs.join(format!("{ticket}-plan.md"));
        let settled = [
            ("criteria", "A", format!("the agreed criteria aren't saved: run `stage.py criteria {ticket} <file>`")),
            ("plan", "A", format!("the plan's Changes table isn't in {}: write it from the template in {}", plan.display(), skill_file("implement", "references/plan.md").display())),
            ("done", "B", format!("nothing is saved as done: run `stage.py done {ticket} \"<layer or criterion, and what passed>\"`")),
        ];
        let reached = stage_of(self.phase).max(furthest_stage(state));
        let missing = |part: &str, settled_in: &str| {
            let found = parts.iter().find(|(name, _)| *name == part);
            found.map_or(reached > settled_in, |(_, path)| *path == self.path())
        };
        settled
            .into_iter()
            .filter(|(part, settled_in, _)| missing(part, settled_in))
            .map(|(_, _, says)| says)
            .collect()
    }

    pub fn require(&self, state: &Value, why: &str) -> Result<Option<f64>, String> {
        let problems = self.problems(state, state["handoff_time"].as_f64());
        if problems.is_empty() {
            return Ok(self.written());
        }
        Err(format!(
            "{why}, so write the handoff before this session ends:\n1. Save the criteria, plan and work done where the list below says they aren't: in an older run the last handoff may hold the only copy.\n2. Overwrite {} from the template in {}; the first line says 'next is {}', and it holds only decisions and open questions. Then rerun this command.\nIf writing it is blocked, this session can't write the run data: tell the developer, and see runData in setup-workflow's references/settings.md.\nNot ready yet:\n- {}",
            self.path().display(),
            skill_file("implement", "references/handoff.md").display(),
            self.phase,
            problems.join("\n- ")
        ))
    }
}

fn furthest_stage(state: &Value) -> &'static str {
    let ran = state["phases_of"].as_object().into_iter().flatten();
    let ran = ran.flat_map(|(_, phases)| phases.as_array().into_iter().flatten());
    ran.chain([&state["phase"]])
        .filter_map(|phase| PHASES.into_iter().find(|known| phase == known))
        .map(stage_of)
        .max()
        .unwrap_or("A")
}
