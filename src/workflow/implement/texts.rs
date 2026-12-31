use super::{phase_of, Ticket};
use crate::gate::waiting_phase;
use crate::launch::{Ask, Mode, STAGE};
use crate::repo::quote;
use crate::runs::stage_of;
use serde_json::Value;
use std::env;
use std::path::Path;

const AUTO: [&str; 4] = ["build", "review", "verify", "retro"];
const CLOSES: &str = " When the stage is over, end your turn without offering another session: the next stage opens in this terminal once this conversation closes. If it is still open after that, ask me to close it.";

#[derive(Clone, Copy, PartialEq)]
pub enum How {
    Terminal,
    Here,
    Background,
}

pub fn jig() -> String {
    let path = env::current_exe();
    path.map_or_else(|_| "jig".to_string(), |path| quote(&path.to_string_lossy()))
}

impl Ticket<'_> {
    pub fn ask(&self, state: &Value, how: How) -> Result<Ask, String> {
        let phase = phase_of(state);
        let request = format!("Carry on ticket {} in this conversation.", self.run.name);
        let follow = self.run.workflow.follow(&request, "implement", &[])?;
        let waits = waiting_phase(state)?.map_or_else(String::new, |phase| {
            format!(" Starting the {phase} phase waits for my yes: show me what it rests on, then ask me once.")
        });
        let rules = match how {
            How::Terminal => self.while_i_watch() + CLOSES,
            How::Here => self.while_i_watch() + &self.hands_on(),
            How::Background => self.alone(),
        };
        let out = if matches!(phase, "deploy" | "verify") && how != How::Background {
            format!("\n{}", self.outward(state, false))
        } else {
            String::new()
        };
        let text = format!(
            "{follow}First run {}. It prints the phase and its brief: carry on from there, and don't redo a finished phase.{waits}\n{}{rules}{out}",
            self.run.join_ticket(),
            self.place(state)
        );
        let background = how == How::Background;
        let ask = self.run.ask(STAGE, &text);
        Ok(Ask {
            mode: if background {
                Mode::Background
            } else {
                ask.mode
            },
            worktree: self.folder(state),
            model: Some((self.rules.model)(stage_of(phase)).to_string()),
            phase: Some(phase.to_string()),
            auto: background && AUTO.contains(&phase),
            ..ask
        })
    }

    fn place(&self, state: &Value) -> String {
        if let Some(worktree) = state["owner"]["worktree"].as_str() {
            if Path::new(worktree).is_dir() {
                return format!("Work only in the run's worktree, {worktree}.\n");
            }
            let gone = format!("The run's worktree, {worktree}, is gone");
            if phase_of(state) == "retro" {
                return format!(
                    "{gone}: do the retro from the main checkout, where this conversation opens.\n"
                );
            }
            let branch = state["owner"]["branch"].as_str().unwrap_or_default();
            return format!("{gone}. Before that command, check {branch} out in a worktree at `{worktree}` again, then run it from there, and work only there.\n");
        }
        if stage_of(phase_of(state)) == "A" {
            return String::new();
        }
        let folder = self.run.workflow.settings.worktrees().join(self.run.name);
        format!(
            "The run has no branch yet: cut the branch in a new worktree at `{}`, run the start command again from there, and work only there.\n",
            folder.display()
        )
    }

    fn while_i_watch(&self) -> String {
        let (jig, name) = (jig(), self.run.name);
        format!(
            "When a phase is done, run `{jig} advance {name} <next phase>` without --approved. If it says the checkpoint waits for me, show me the report and ask. An answer is a yes only when I say so in this conversation: a finished handoff isn't one. On my yes, run it again with --approved. If this host's guard refuses that command, stop and tell me: this host can't end the stage, and `{jig} implement --host claude {name}` carries the ticket on, once you tell that session to take the run over."
        )
    }

    fn hands_on(&self) -> String {
        let (jig, name) = (jig(), self.run.name);
        format!(
            " When this conversation's stage is over, don't offer another session: run `{jig} implement {name}` here, as a command on its own, in the background if this host limits how long a command runs: it takes as long as the stage does. It runs the next stage in the background and prints that stage's report and what it needs from me. Show me both, and never answer for me: on my yes run `{jig} implement {name} --approved <phase>`, and for any other answer `{jig} implement {name} --say '<my words>'`. If its output is lost or you can't read it, wait for it to end and run `{jig} implement {name}` again: it prints the report again and repeats nothing."
        )
    }

    fn alone(&self) -> String {
        let (jig, name) = (jig(), self.run.name);
        format!(
            "This stage runs in the background, so nobody can answer during your turn. When you need me, end your turn with the question and what it rests on; my answer arrives as your next message. I can also send words while you work, which arrive in the middle of your turn: read them and act on them as they come, and never take them as a yes. When a phase is done, run `{jig} advance {name} <next phase>`, never with --approved: if it says the checkpoint waits for me, end your turn with the report. End your turn after every move to another phase too, even when nothing waited, and I start the next one. If you are refused a command you need, say which and end your turn. Never push, open a pull request or write to a tracker here, whatever I answer: that happens in the conversation I started the ticket in. At review, once each finding is fixed or left with its reason, run the checks, save the pull request's body to {}, then run `{jig} triage {name}`, which adds a `- Leaves` line to it for each left finding that breaks a criterion.",
            self.pr_body()
        )
    }

    fn without_auto(&self, phase: &str) -> String {
        if AUTO.contains(&phase) {
            return String::new();
        }
        format!(
            " The {phase} phase doesn't run in auto mode: if this stage was refused commands it needs, `jig implement {}` in a terminal carries it on.",
            self.run.name
        )
    }

    pub fn report_to_developer(&self, state: &Value, result: &str) -> Result<String, String> {
        let (name, phase) = (self.run.name, phase_of(state));
        let needs = match waiting_phase(state)? {
            Some(next) => format!("The {next} phase waits for your yes, which only `jig implement {name}` in a terminal takes. Any other answer goes there or on the run's page in `jig ui`."),
            None => format!("The stage waits for your answer: give it on the run's page in `jig ui`, or with `jig implement {name}` in a terminal."),
        };
        let refused = self.without_auto(phase);
        Ok(format!(
            "{result}\n\nThat was the {phase} phase of {name}. {needs}{refused}\n"
        ))
    }

    pub fn report(&self, state: &Value, result: &str) -> Result<String, String> {
        let (jig, name, phase) = (jig(), self.run.name, phase_of(state));
        let needs = match waiting_phase(state)? {
            Some(next) => format!("The {next} phase waits for the developer's yes: on it, run `{jig} implement {name} --approved {next}`."),
            None if phase == "verify" => format!("{}\nWhen the pull request is open and the developer says to start the retro, run `{jig} implement {name} --approved retro`.", self.outward(state, true)),
            None => "The stage waits for the developer's answer.".to_string(),
        };
        let refused = self.without_auto(phase);
        Ok(format!(
            "{result}\n\nThat was the {phase} phase of {name}. Show the developer the report, and never answer for them. {needs} For any other answer, run `{jig} implement {name} --say '<their words>'`.{refused}\n"
        ))
    }
}
