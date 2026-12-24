pub mod implement;
pub mod implement_spec;
pub mod resume;
pub mod retro;
pub mod review;
mod run;
pub mod spec;
pub mod tickets;

use crate::cli::{Failure, Outcome};
use crate::launch::{parse, Ask, Hosts, Launcher, Mode};
use crate::repo::Settings;
use std::fmt::Write as _;
use std::fs;
use std::path::{Path, PathBuf};

const YES_FIRST: &str = "Starting this isn't approval: ask me before anything leaves this machine (an issue, a comment, a push or a pull request), and do it only once I say yes in this conversation.";
const FRESH_AGENTS: &str = "Start each reviewer and grader as a fresh agent, with only what the skill gives it. If this host can't start one, stop and tell me: never review or grade in this conversation.";

pub struct Workflow<'a> {
    settings: Settings,
    launcher: Launcher,
    named: Option<&'a str>,
    folder: PathBuf,
}

impl<'a> Workflow<'a> {
    fn load(roster: &'static Hosts, cwd: &Path, named: Option<&'a str>) -> Result<Self, String> {
        let settings = Settings::load(cwd)?;
        let launcher = Launcher::new(roster, &settings)?;
        if let Some(name) = named {
            launcher.host(name)?;
        }
        Ok(Workflow {
            settings,
            launcher,
            named,
            folder: fs::canonicalize(cwd).map_err(|e| format!("can't read this folder: {e}"))?,
        })
    }

    pub fn follow(&self, request: &str, skill: &str, steps: &[&str]) -> Result<String, String> {
        let mut text = format!(
            "{request} Read {} and follow it. Where it names another skill you can't load, read that skill's SKILL.md beside it.\n",
            self.settings.skill(skill)?.display()
        );
        for step in steps {
            let additions = self.settings.step_additions(step)?;
            if additions.is_empty() {
                let _ = writeln!(text, "This project adds nothing to the {step} step.");
                continue;
            }
            let _ = writeln!(
                text,
                "This project's additions to the {step} step are already looked up. Read each before that step starts:"
            );
            for path in additions {
                let _ = writeln!(text, "- {}", path.display());
            }
        }
        Ok(text)
    }

    fn ask(&self, role: &str, text: String) -> Ask {
        Ask {
            mode: Mode::Interactive,
            model: None,
            phase: None,
            auto: false,
            role: role.to_string(),
            run: None,
            worktree: self.folder.clone(),
            text,
        }
    }
}

pub fn open(
    roster: &'static Hosts,
    cwd: &Path,
    args: &[String],
    role: &str,
    brief: fn(&Workflow, &[&str]) -> Result<String, Failure>,
) -> Outcome {
    let (options, words) = parse(args, &["host", "resume"]).ok_or(Failure::Usage)?;
    let workflow = Workflow::load(roster, cwd, options.get("host").copied())?;
    let launcher = &workflow.launcher;
    if let Some(launch) = options.get("resume") {
        if options.len() > 1 || !words.is_empty() {
            return Err(Failure::Usage);
        }
        return launcher.resume(launch, Mode::Interactive, Some(role));
    }
    if words.iter().any(|word| word.trim().is_empty()) {
        return Err(Failure::Usage);
    }
    let ask = workflow.ask(role, brief(&workflow, &words)?);
    match launcher.session_here(workflow.named)? {
        Some((host, session)) => launcher.join(host, session, &ask),
        None => launcher.start(&ask, workflow.named, None),
    }
}
