use super::approval::{Answer, Approval};
use super::checks::Place;
use super::integration::{Found, Integration, Record, Squash};
use super::proof::{Proof, Proving};
use super::rules::{allowed, forget, message, send_back, take};
use super::ticket;
use crate::cli::{say, Command, Failure, Outcome};
use crate::repo::Settings;
use crate::runs::{self, Locked};
use serde_json::{json, Value};
use std::fs::File;
use std::path::Path;

const CONFLICT: u8 = 2;
const ASK: u8 = 3;
const FLAGS: [&str; 2] = ["--approved", "--replanned"];

pub const COMMAND: Command = Command {
    name: "merge",
    args: "<run> <ticket> [--approved] [--replanned]",
    about: "Squash-merges a ticket that passed into the integration branch and checks it there, or finishes a merge that was interrupted.",
    run,
};

struct Merge<'a> {
    settings: &'a Settings,
    runs: &'a Path,
    run: &'a str,
    id: &'a str,
    approved: bool,
    replanned: bool,
    place: &'a Place<'a>,
    turn: &'a File,
    branch: String,
}

fn run(cwd: &Path, args: &[String]) -> Outcome {
    let (flags, names): (Vec<&String>, Vec<&String>) =
        args.iter().partition(|arg| arg.starts_with("--"));
    let [run, id] = names[..] else {
        return Err(Failure::Usage);
    };
    if !flags.iter().all(|flag| FLAGS.contains(&flag.as_str())) {
        return Err(Failure::Usage);
    }
    let settings = Settings::load(cwd)?;
    let runs = settings.runs()?;
    let state = runs::spec(&runs, run)?;
    ticket(&state, run, id)?;
    let place = Place::find(&runs, run, None)?;
    let turn = place.turn()?;
    let has = |name: &str| flags.iter().any(|flag| *flag == name);
    let branch = state["branch"].as_str();
    let merge = Merge {
        settings: &settings,
        runs: &runs,
        run,
        id,
        approved: has("--approved"),
        replanned: has("--replanned"),
        place: &place,
        turn: &turn,
        branch: branch
            .ok_or("the run has no integration branch".to_string())?
            .to_string(),
    };
    let record = merge.begin()?;
    let proof = Proving {
        settings: &settings,
        runs: &runs,
        run,
        id,
        place: &place,
        turn: &turn,
    }
    .prove();
    Ok(merge.end(&record, proof)?)
}

impl Merge<'_> {
    fn open(&self) -> Result<Locked, String> {
        let mut held = Locked::open(self.runs, self.run)?;
        held.join()?;
        Ok(held)
    }

    fn git(&self) -> Integration<'_> {
        Integration {
            folder: &self.place.folder,
            branch: &self.branch,
            lock_held_until_git_exits: self.turn,
        }
    }

    fn approval(&self) -> Approval<'_> {
        Approval {
            main: &self.settings.main,
            runs: self.runs,
            run: self.run,
            id: self.id,
            replanned: self.replanned,
        }
    }

    fn again(&self) -> String {
        format!("`~/.jig/bin/jig merge {} {}`", self.run, self.id)
    }

    fn tip(&self, state: &Value) -> Result<String, String> {
        let branch = state["tickets"][self.id]["branch"].as_str();
        self.git().tip(branch.unwrap_or_default())
    }

    fn begin(&self) -> Result<Record, Failure> {
        let mut held = self.open()?;
        self.finish_others_first(&mut held)?;
        if let Some(record) = self.left_behind(&mut held)? {
            say(&format!(
                "{}: carrying on with the merge an interruption left at {:.7}\n",
                self.id,
                record.left_at()
            ))?;
            return Ok(record);
        }
        allowed(self.runs, self.run, self.id, &held.state, self.replanned)?;
        let tip = self.tip(&held.state)?;
        match self.approval().answer(&mut held, &tip, self.approved)? {
            Answer::Yes(by) => self.start(&mut held, tip, by),
            Answer::Ask(question) => Err(Failure::Stopped(ASK, question)),
        }
    }

    fn finish_others_first(&self, held: &mut Locked) -> Result<(), String> {
        let tickets = held.state["tickets"].as_object();
        let others: Vec<(String, Value)> = tickets
            .into_iter()
            .flatten()
            .filter(|(id, ticket)| *id != self.id && !ticket["merging"].is_null())
            .map(|(id, ticket)| (id.clone(), ticket["merging"].clone()))
            .collect();
        for (id, saved) in others {
            let found = Record::read(&saved).map(|record| self.git().find(&record));
            if !matches!(found.transpose()?, Some(Found::Nothing)) {
                return Err(format!(
                    "ticket {id}'s merge was interrupted: finish it first with `~/.jig/bin/jig merge {} {id}`",
                    self.run
                ));
            }
            forget(&mut held.state, &id);
        }
        Ok(())
    }

    fn left_behind(&self, held: &mut Locked) -> Result<Option<Record>, String> {
        let saved = held.state["tickets"][self.id]["merging"].clone();
        if saved.is_null() {
            return Ok(None);
        }
        let mut record = Record::read(&saved).ok_or_else(|| {
            let id = self.id;
            format!("ticket {id} can't merge: its merge record in the run's state is damaged")
        })?;
        match self.git().find(&record)? {
            Found::Nothing => (),
            Found::Staged => self.git().unstage(&record)?,
            Found::Edited(found) | Found::Other(found) => return Err(self.stopped(&record, &found)),
            Found::Committed(commit) => {
                record.commit = Some(commit);
                if self.tip(&held.state)? == record.from
                    && allowed(self.runs, self.run, self.id, &held.state, record.replanned).is_ok()
                {
                    self.save(held, &record)?;
                    return Ok(Some(record));
                }
                self.git().undo(&record)?;
            }
        }
        forget(&mut held.state, self.id);
        held.save_with_agents()?;
        Ok(None)
    }

    fn stopped(&self, record: &Record, found: &str) -> String {
        format!(
            "ticket {} can't merge: {found}\nNothing was changed. {}",
            self.id,
            self.way_out(record)
        )
    }

    fn way_out(&self, record: &Record) -> String {
        format!(
            "Its merge carries on only from where it left the integration worktree: {} at {:.7}, with no changes to tracked files. Move what you want to keep to a branch of its own and put {0} back there, then run {} again.",
            self.branch,
            record.left_at(),
            self.again()
        )
    }

    fn start(&self, held: &mut Locked, from: String, by: &str) -> Result<Record, Failure> {
        let git = self.git();
        let onto = git.clean_head()?;
        let tree = match git.squash(&onto, &from)? {
            Some(Squash::Tree(tree)) => tree,
            Some(Squash::Conflict(files)) => return Err(self.conflict(held, &files)?),
            None => {
                let branch = held.state["tickets"][self.id]["branch"].as_str();
                let (branch, onto) = (branch.unwrap_or_default(), &self.branch);
                return Err(format!("{branch} has nothing to merge into {onto}").into());
            }
        };
        let mut record = Record {
            from,
            onto,
            tree,
            message: message(&held.state, self.id),
            commit: None,
            approved_by: by.to_string(),
            replanned: self.replanned,
        };
        self.save(held, &record)?;
        match git.commit(&record) {
            Ok(commit) => {
                record.commit = Some(commit);
                self.save(held, &record)?;
                Ok(record)
            }
            Err(why) => {
                self.left_behind(held)
                    .map_err(|left| format!("{why}\n\n{left}"))?;
                Err(why.into())
            }
        }
    }

    fn conflict(&self, held: &mut Locked, files: &[String]) -> Result<Failure, String> {
        let ticket = &mut held.state["tickets"][self.id];
        ticket["status"] = json!("conflict");
        let message = format!(
            "conflict: merger needed for {} in {}. In {}, merge {onto} into {} and resolve, then run {} again",
            self.id,
            files.join(", "),
            ticket["worktree"].as_str().unwrap_or("its worktree"),
            ticket["branch"].as_str().unwrap_or("its branch"),
            self.again(),
            onto = self.branch
        );
        held.save_with_agents()?;
        Ok(Failure::Stopped(CONFLICT, message))
    }

    fn save(&self, held: &mut Locked, record: &Record) -> Result<(), String> {
        held.state["tickets"][self.id]["merging"] = record.saved();
        held.save_with_agents()
    }

    fn end(&self, record: &Record, proof: Proof) -> Result<String, String> {
        let mut held = self.open()?;
        match proof {
            Proof::Passed(how) => {
                let so_far = format!("checks passed after merging {}", self.id);
                self.still_there(record, &so_far)?;
                let Some(why) = self.changed_since(record, &held.state)? else {
                    return self.finish(&mut held, record, &how);
                };
                self.undo(record, &so_far)?;
                forget(&mut held.state, self.id);
                held.save_with_agents()?;
                Err(why)
            }
            Proof::Failed { tail, log } => {
                let so_far = format!("{tail}\n\nchecks FAILED after merging {}", self.id);
                let stashed = self.set_aside(record, &so_far)?;
                self.undo(record, &so_far)
                    .map_err(|why| format!("{why}\n{stashed}").trim_end().to_string())?;
                let next = send_back(&mut held.state, self.id);
                held.save_with_agents()?;
                Err(format!("{tail}\n\nchecks failed after merging {}, so the merge was undone (full output in {}). {stashed}{next}", self.id, log.display()))
            }
            Proof::NotRun { why, undone } => {
                self.undo(record, &format!("{why}\n\nThe merge should be undone"))?;
                forget(&mut held.state, self.id);
                held.save_with_agents()?;
                Err(format!("{why}\n\n{undone}"))
            }
        }
    }

    fn changed_since(&self, record: &Record, state: &Value) -> Result<Option<String>, String> {
        if self.tip(state)? != record.from {
            let branch = state["tickets"][self.id]["branch"].as_str();
            return Ok(Some(format!(
                "{} changed while its merge was checked, so the merge was undone. Run {} again",
                branch.unwrap_or_default(),
                self.again()
            )));
        }
        let refused = allowed(self.runs, self.run, self.id, state, record.replanned).err();
        Ok(refused.map(|why| {
            format!("{why}\n\nThis came up while the merge was checked, so the merge was undone.")
        }))
    }

    fn still_there(&self, record: &Record, so_far: &str) -> Result<(), String> {
        let found = match self.git().find(record)? {
            Found::Committed(_) => return Ok(()),
            Found::Edited(found) => {
                let kept = self.kept(record, so_far, &found);
                return Err(format!("{kept} The checks or the setup may have made these changes: if so, commit them on ticket {}'s branch and discard them here, then run {} again.", self.id, self.again()));
            }
            Found::Other(found) => found,
            Found::Nothing | Found::Staged => format!(
                "{:.7}, its merge commit, is no longer on {}",
                record.left_at(),
                self.branch
            ),
        };
        Err(self.kept(record, so_far, &found))
    }

    fn kept(&self, record: &Record, so_far: &str, found: &str) -> String {
        format!(
            "{so_far}, but {found}\nNothing there was changed. {}",
            self.way_out(record)
        )
    }

    fn set_aside(&self, record: &Record, so_far: &str) -> Result<String, String> {
        let Found::Edited(found) = self.git().find(record)? else {
            return Ok(String::new());
        };
        let (at, id, run) = (record.left_at(), self.id, self.run);
        let name = format!("jig: changes when the checks failed on {at:.7}, ticket {id} of {run}");
        self.git().stash(&name).map_err(|why| {
            self.kept(
                record,
                so_far,
                &format!("{found}\nThey can't be stashed: {why}"),
            )
        })?;
        Ok(format!("The changes to tracked files in the integration worktree are in the git stash \"{name}\". "))
    }

    fn undo(&self, record: &Record, so_far: &str) -> Result<(), String> {
        self.still_there(record, so_far)?;
        self.git()
            .undo(record)
            .map_err(|why| self.kept(record, so_far, &format!("the merge can't be undone: {why}")))
    }

    fn finish(&self, held: &mut Locked, record: &Record, how: &str) -> Result<String, String> {
        let (id, commit) = (self.id, record.left_at());
        let ticket = &mut held.state["tickets"][id];
        ticket["merged"] = json!(commit);
        ticket["status"] = json!("merged");
        ticket["approvedBy"] = json!(record.approved_by);
        let report = ticket["report"].clone();
        let replanned = take(ticket, "replannedAfter").is_some_and(|after| after == report);
        if replanned {
            self.approval().log(
                &format!("merged ticket {id} on its re-recorded plan diagram, without a fresh report"),
                "the ISSUES report's only issue was the diagram, and the developer agreed the new plan",
            )?;
        }
        forget(&mut held.state, id);
        let first = held.state["firstMerge"].is_null();
        if first {
            held.state["firstMerge"] = json!(commit);
        }
        held.save_with_agents()?;
        let draft = if first {
            "First merge: if the tracker closes work through PRs, open the draft PR now (skill step 3).\n"
        } else {
            ""
        };
        Ok(format!(
            "{id}: merged into {} as {commit:.7}; {how}.\n{draft}Next: `~/.jig/bin/jig next {}`\n",
            self.branch, self.run
        ))
    }
}
