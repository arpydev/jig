use super::handoff::Handoff;
use super::leaving::{clean, in_its_worktree, uncommitted};
use super::said::Brief;
use super::{add_once, list, open, python, HostRules};
use crate::cli::{say, Failure, Outcome};
use crate::policy::{lists, stage_over};
use crate::repo::Settings;
use crate::runs::{calling_session, Locked};
use serde_json::{json, Value};
use std::path::Path;

pub const ARGS: &str = "<ticket> [--oversized]";
pub const ABOUT: &str = "Lets this session go of a ticket run mid-stage, so that a new session can adopt it. Moves no phase and is never a yes to a checkpoint; it can't be undone.";

struct Free<'a> {
    rules: &'a HostRules,
    cwd: &'a Path,
    main: &'a Path,
    runs: &'a Path,
    ticket: &'a str,
    session: &'a str,
    oversized: bool,
}

pub fn free(rules: &HostRules, cwd: &Path, args: &[String]) -> Outcome {
    let (ticket, oversized) = match args {
        [ticket] => (ticket, false),
        [ticket, flag] if flag == "--oversized" => (ticket, true),
        _ => return Err(Failure::Usage),
    };
    let settings = Settings::load(cwd)?;
    let runs = settings.runs()?;
    let session = calling_session()?.ok_or("no session id: set JIG_SESSION_ID".to_string())?;
    let free = Free {
        rules,
        cwd,
        main: &settings.main,
        runs: &runs,
        ticket,
        session: &session,
        oversized,
    };
    let mut held = open(&runs, ticket)?;
    let said = free.let_go(&mut held)?;
    let state_file = held.state_file();
    drop(held);
    say(&said)?;
    python(cwd, &["stats", &state_file.to_string_lossy(), &session]);
    (rules.stage_ended)(&runs, ticket);
    Ok(String::new())
}

impl Free<'_> {
    fn holds(&self, state: &Value) -> Result<(), String> {
        let ticket = self.ticket;
        if lists(state, "freed", self.session) {
            return Err(format!("this session already freed {ticket}; `~/.jig/bin/jig advance {ticket} --check` prints the brief for the new one"));
        }
        if !lists(state, "sessions", self.session) || stage_over(state, self.session) {
            return Err(format!(
                "this session doesn't hold {ticket}, and a session can free only its own hold"
            ));
        }
        if state["finished"].is_string() {
            return Err(format!("run {ticket} is finished; nothing holds it"));
        }
        Ok(())
    }

    fn let_go(&self, held: &mut Locked) -> Result<String, String> {
        self.holds(&held.state)?;
        let in_retro = held.state["phase"] == "retro";
        in_its_worktree(&mut held.state, self.cwd, self.main, in_retro)?;
        match held.state["owner"]["worktree"].as_str() {
            Some(_) => uncommitted(&held.state)?,
            None => clean(self.cwd)?,
        }
        let ticket = self.ticket;
        let phase = held.state["phase"].as_str().unwrap_or_default().to_string();
        let handoff = Handoff {
            cwd: self.cwd,
            runs: self.runs,
            ticket,
            phase: &phase,
            oversized: self.oversized,
        };
        let why = format!("freeing the run hands the {phase} phase to a fresh session");
        let written = handoff.require(&held.state, &why)?;
        let state = &mut held.state;
        add_once(list(state, "ended_sessions"), self.session);
        add_once(list(state, "freed"), self.session);
        list(state, "stay").retain(|session| session != self.session);
        state["handoff_time"] = json!(written);
        let brief = Brief {
            rules: self.rules,
            state,
            ticket,
            phase: &phase,
            handoff: &handoff.path(),
            oversized: self.oversized,
        };
        let said = format!(
            "{ticket}: freed from this session, still at the {phase} phase.\n{}If `jig` opened this session, end the turn instead: `jig` opens the next one.\n",
            brief.to_offer()
        );
        held.save()?;
        Ok(said)
    }
}
