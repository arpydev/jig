use super::{Workflow, FRESH_AGENTS, YES_FIRST};
use crate::cli::{Failure, Outcome};
use crate::launch::{parse, Ask, Hosts, InRun};
use crate::repo::script;
use serde_json::Value;
use std::path::Path;

pub struct Run<'a> {
    pub workflow: Workflow<'a>,
    pub name: &'a str,
}

pub fn names<'a>(state: &'a Value, key: &str) -> Vec<&'a str> {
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
        let name = self.name;
        format!("`python3 {drive} join {name}`, then `~/.jig/bin/jig status {name} --spec`")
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
}
