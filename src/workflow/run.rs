use super::{Workflow, FRESH_AGENTS, YES_FIRST};
use crate::cli::{Failure, Outcome};
use crate::gate::waiting_phase;
use crate::launch::{parse, Ask, Hosts, InRun};
use crate::repo::script;
use serde_json::Value;
use std::path::{Path, PathBuf};

pub struct Run<'a> {
    pub workflow: Workflow<'a>,
    pub name: &'a str,
}

fn names<'a>(state: &'a Value, key: &str) -> Vec<&'a str> {
    let list = state[key].as_array().into_iter().flatten();
    list.filter_map(Value::as_str).collect()
}

pub fn finished(run: &str) -> String {
    format!("Run {run} is finished: nothing is left to carry on.\n")
}

impl<'a> Run<'a> {
    pub fn named_in(
        roster: &'static Hosts,
        cwd: &Path,
        args: &'a [String],
    ) -> Result<Run<'a>, Failure> {
        let (options, words) = parse(args, &["host"]).ok_or(Failure::Usage)?;
        let [name] = words[..] else {
            return Err(Failure::Usage);
        };
        let workflow = Workflow::load(roster, cwd, options.get("host").copied())?;
        Ok(Run { workflow, name })
    }

    pub fn join_spec(&self) -> String {
        let drive = script("implement-spec", "drive.py");
        format!("`python3 {drive} status {}`", self.name)
    }

    pub fn join_ticket(&self) -> String {
        let stage = script("implement", "stage.py");
        format!("`python3 {stage} start {}`", self.name)
    }

    pub fn ask(&self, role: &str, text: &str) -> Ask {
        let text = format!("{text}\n{FRESH_AGENTS}\n{YES_FIRST}");
        Ask {
            run: Some(self.name.to_string()),
            worktree: self.workflow.settings.main.clone(),
            ..self.workflow.ask(role, text)
        }
    }

    pub fn opening<'b>(&'b self, ask: &'b Ask) -> InRun<'b> {
        InRun {
            ask,
            named: self.workflow.named,
            usual: None,
            any_role: false,
            over: Vec::new(),
        }
    }

    pub fn open(&self, work: &InRun) -> Outcome {
        self.workflow.launcher.open_in_run(work)
    }

    pub fn spec(&self, any_role: bool) -> Outcome {
        let request = format!("Implement the spec {} in this conversation.", self.name);
        let steps = ["build", "verify"];
        let follow = self.workflow.follow(&request, "implement-spec", &steps)?;
        self.workflow.settings.has_worker()?;
        let join = self.join_spec();
        let ask = self.ask("implement-spec", &format!(
            "{follow}First run {join}. If it shows a run, carry on from where it stands: don't start the run again, and leave merged tickets alone. If there is no run yet, begin at the skill's step 1."
        ));
        self.open(&InRun {
            any_role,
            ..self.opening(&ask)
        })
    }

    pub fn ticket(&self, state: &Value) -> Outcome {
        let request = format!("Carry on ticket {} in this conversation.", self.name);
        let follow = self.workflow.follow(&request, "implement", &[])?;
        let waits = waiting_phase(state)?.map_or_else(String::new, |phase| {
            format!(" Starting the {phase} phase waits for my yes: show me what it rests on, then ask me once.")
        });
        let join = self.join_ticket();
        let mut ask = self.ask("implement", &format!(
            "{follow}First run {join}. It prints the phase and its brief: carry on from there, and don't redo a finished phase.{waits}"
        ));
        let owner = &state["owner"];
        let folder = owner["worktree"].as_str().map(PathBuf::from);
        if let Some(folder) = folder.filter(|folder| folder.is_dir()) {
            ask.worktree = folder;
        }
        let stay = names(state, "stay");
        let mut over = names(state, "ended_sessions");
        over.retain(|session| !stay.contains(session));
        self.open(&InRun {
            usual: state["next_host"].as_str().or(owner["host"].as_str()),
            any_role: true,
            over,
            ..self.opening(&ask)
        })
    }
}
