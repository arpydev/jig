use super::leaving::git;
use super::Step;
use crate::cli::Failure;
use crate::runs::{place_of, Locked, PHASES};
use crate::status::checkpoint_after;
use crate::transition::python;
use serde_json::{json, Value};

pub const WAITS: u8 = 3;
const MAY_PASS_AT_A_LEVEL: &str = "layer";

pub struct Passed {
    pub note: String,
    pub retried: bool,
}

fn passes(from: &str, to: &str) -> Vec<&'static str> {
    let between = PHASES.iter().take(place_of(to)).skip(place_of(from));
    let mut names: Vec<&str> = between
        .filter_map(|phase| checkpoint_after(phase))
        .collect();
    names.sort_by_key(|name| *name == MAY_PASS_AT_A_LEVEL);
    names.dedup();
    names
}

impl Step<'_> {
    pub fn checkpoint(&self, held: &mut Locked) -> Result<Passed, Failure> {
        let phase = self.asked.phase;
        let from = held.state["phase"].as_str().unwrap_or_default().to_string();
        let names = passes(&from, phase);
        let mut passed = Passed {
            note: String::new(),
            retried: false,
        };
        if names.is_empty() {
            return Ok(passed);
        }
        let commit = git(self.cwd, &["rev-parse", "--verify", "--quiet", "HEAD"]);
        let with = self.asked.flags();
        let entry = |mut entry: Value| {
            if !with.is_empty() {
                entry["with"] = json!(with);
            }
            entry
        };
        let yes = entry(json!({"phase": phase, "status": "approved", "commit": commit}));
        passed.retried = held.state["checkpoint"] == yes;
        if self.asked.approved || passed.retried {
            Self::keep(held, yes)?;
            return Ok(passed);
        }
        for name in names {
            if !self.gate(name, &from)? {
                Self::keep(held, entry(json!({"phase": phase, "status": "waiting"})))?;
                return Err(Failure::Stopped(WAITS, self.question(name, &from)?));
            }
            passed.note = format!(
                "{}{}: passed the {name} checkpoint without asking; the autonomy level allows it.\n",
                passed.note,
                self.asked.ticket
            );
        }
        Ok(passed)
    }

    fn keep(held: &mut Locked, checkpoint: Value) -> Result<(), String> {
        held.state["checkpoint"] = checkpoint;
        held.save()
    }

    fn gate(&self, name: &str, from: &str) -> Result<bool, String> {
        let (ticket, to) = (&self.asked.ticket, self.asked.phase);
        let what = format!("{ticket} moves from {from} to {to}");
        let asked = ["gate", ticket, name, &what];
        python(
            &self.settings.main,
            "implement",
            "scripts/for_jig.py",
            &asked,
        )
        .map(|answer| answer == "go")
    }

    fn question(&self, name: &str, from: &str) -> Result<String, String> {
        let level = python(
            &self.settings.main,
            "grade-run",
            "scripts/ledger.py",
            &["level"],
        )?;
        let ticket = &self.asked.ticket;
        Ok(format!(
            "{ticket}: the {name} checkpoint waits for the developer (autonomy level {level}). Show them what the {from} phase did; on their yes, run this command again with --approved."
        ))
    }
}
