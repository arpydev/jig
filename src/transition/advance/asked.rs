use super::HostRules;
use crate::cli::Failure;
use crate::runs::PHASES;
use std::collections::BTreeMap;

const WITH_A_VALUE: [&str; 4] = [NO_PR, SKIP_DIAGRAM, NOT_SIGNED_OFF, "--to"];
pub const NO_PR: &str = "--no-pr";
pub const SKIP_DIAGRAM: &str = "--skip-diagram";
pub const NOT_SIGNED_OFF: &str = "--not-signed-off";

pub enum Asked {
    Check { ticket: String, oversized: bool },
    Move(Move),
}

pub struct Move {
    pub ticket: String,
    pub phase: &'static str,
    pub reopen: bool,
    pub approved: bool,
    pub oversized: bool,
    pub to: Option<String>,
    reasons: BTreeMap<String, String>,
}

impl Move {
    pub fn reason(&self, flag: &str) -> Option<&str> {
        self.reasons.get(flag).map(String::as_str)
    }

    pub fn flags(&self) -> Vec<&str> {
        let given = self.reasons.iter();
        let mut flags: Vec<&str> = given
            .flat_map(|(flag, reason)| [flag.as_str(), reason])
            .collect();
        flags.extend(self.to.iter().flat_map(|host| ["--to", host]));
        flags.extend(self.oversized.then_some("--oversized"));
        flags
    }
}

struct Words<'a> {
    names: Vec<&'a str>,
    flags: Vec<&'a str>,
    values: BTreeMap<String, String>,
}

impl<'a> Words<'a> {
    fn split(args: &'a [String]) -> Result<Words<'a>, Failure> {
        let mut words = Words {
            names: Vec::new(),
            flags: Vec::new(),
            values: BTreeMap::new(),
        };
        let mut left = args.iter().map(String::as_str);
        while let Some(word) = left.next() {
            if WITH_A_VALUE.contains(&word) {
                let value = left.next().ok_or(Failure::Usage)?.to_string();
                if words.values.insert(word.to_string(), value).is_some() {
                    return Err(Failure::Usage);
                }
            } else if word.starts_with("--") {
                words.flags.push(word);
            } else {
                words.names.push(word);
            }
        }
        Ok(words)
    }

    fn only(&self, known: &[&str]) -> bool {
        self.flags.iter().all(|flag| known.contains(flag))
    }
}

impl Asked {
    pub fn read(args: &[String], rules: &HostRules) -> Result<Asked, Failure> {
        let mut words = Words::split(args)?;
        let has = |flag: &str| words.flags.contains(&flag);
        let (reopen, approved, oversized) =
            (has("--reopen"), has("--approved"), has("--oversized"));
        let (ticket, phase) = match words.names[..] {
            [ticket] if has("--check") => {
                if words.values.is_empty() && words.only(&["--check", "--oversized"]) {
                    let ticket = ticket.to_string();
                    return Ok(Asked::Check { ticket, oversized });
                }
                return Err(Failure::Usage);
            }
            [ticket, phase] => (ticket.to_string(), phase),
            _ => return Err(Failure::Usage),
        };
        let phase = PHASES.into_iter().find(|known| *known == phase);
        let known = words.only(&["--reopen", "--approved", "--oversized"]);
        if !known || reopen && (approved || !words.values.is_empty()) {
            return Err(Failure::Usage);
        }
        let to = words.values.remove("--to");
        if to.as_ref().is_some_and(|to| !rules.has(to)) {
            return Err(Failure::Usage);
        }
        if words.values.values().any(|reason| reason.trim().is_empty()) {
            return Err("a reason flag needs the reason itself".to_string().into());
        }
        Ok(Asked::Move(Move {
            ticket,
            phase: phase.ok_or(Failure::Usage)?,
            reopen,
            approved,
            oversized,
            to,
            reasons: words.values,
        }))
    }
}
