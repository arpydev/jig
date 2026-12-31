use super::choose::check_installed;
use super::{resume_command, Ask, Event, Host, InRun, Launch, Launcher, Mode, Status};
use crate::cli::Outcome;
use crate::policy::is_the_launch;
use std::fs::File;

pub struct Turn<'a> {
    pub ask: &'a Ask,
    pub words: &'a str,
    pub answer: Option<&'a str>,
    pub message: Option<&'a str>,
}

impl Launch {
    pub fn session_id(&self) -> &str {
        self.session.as_ref().unwrap_or(&self.id)
    }

    pub fn folder_is_gone(&self) -> bool {
        !self.ask.worktree.is_dir()
    }

    pub fn say_where_next(&self, ask: &Ask) {
        eprintln!(
            "{} is gone, so a fresh session carries on in {}.",
            self.ask.worktree.display(),
            ask.worktree.display()
        );
    }

    pub fn handed_on(&self) -> String {
        let report = self.result.as_ref().map_or_else(String::new, |result| {
            format!("\n\nThe session before this one ended with this report:\n{result}")
        });
        report + &self.last_answer()
    }

    pub fn last_answer(&self) -> String {
        self.said.as_ref().map_or_else(String::new, |said| {
            format!("\n\nMy last answer, which you may not have read: {said}")
        })
    }
}

impl Launcher {
    pub fn in_background(&self, session: &str) -> Result<bool, String> {
        Ok(self.records.readable()?.any(|launch| {
            let background = launch.ask.mode == Mode::Background;
            let id = Some(launch.id.as_str());
            is_the_launch(background, launch.session.as_deref(), id, session)
        }))
    }

    pub fn stage_open(&self, work: &InRun) -> Result<Option<Launch>, String> {
        let open = self.still_open(work.ask)?;
        Ok(self.stopped(work, &open).cloned())
    }

    pub fn end_all(&self, ask: &Ask) -> Result<(), String> {
        self.set_aside(&self.still_open(ask)?)
    }

    pub fn begin(&self, work: &InRun) -> Outcome {
        let host = self.choose(work.named, work.usual)?;
        let lock = self.records.lock()?;
        let open = self.open_now(work.ask)?;
        let busy = open.iter().find_map(|launch| self.busy(launch));
        let now = self.stopped(work, &open);
        let now = now.map(|_| "was opened just now. Ask again".to_string());
        if let Some(state) = busy.or(now) {
            return Err(format!("nothing was started: this stage {state}").into());
        }
        for mut launch in open {
            launch.status = Status::Ended;
            self.records.save(&launch)?;
        }
        let launch = Launch::new(host.name(), work.ask)?;
        self.records.save(&launch)?;
        let command = host.start(&launch);
        let prompt = launch.prompt();
        self.run(host, launch, command, prompt, lock)
    }

    pub fn next_turn(&self, known: &Launch, turn: &Turn) -> Outcome {
        let lock = self.records.lock()?;
        let mut launch = self.records.load(&known.id)?;
        let moved = (launch != *known).then(|| "was carried on just now. Ask again".to_string());
        if let Some(state) = self.busy(&launch).or(moved) {
            return Err(format!("launch {} {state}", launch.id).into());
        }
        let host = self.host(&launch.host)?;
        check_installed(host)?;
        if let Some(answer) = turn.answer {
            launch.said = Some(answer.to_string());
        }
        if launch.folder_is_gone() && turn.message.is_none() {
            return self.next_turn_elsewhere(host, launch, turn.ask, lock);
        }
        let session = self.known_session(host, &launch)?;
        launch.ask.mode = Mode::Background;
        launch.ask.auto = turn.ask.auto;
        launch.ask.phase.clone_from(&turn.ask.phase);
        launch.turn.get_or_insert(0);
        launch.result = None;
        let command = host.resume(&launch, &session, None);
        launch.session = Some(session);
        let prompt = format!("{}\n\n{}", launch.marker(), turn.words);
        self.leave_behind(&launch.id, turn.message)?;
        if let Some(message) = turn.message {
            self.pass_in(message)?;
        }
        let id = launch.id.clone();
        let done = self.run(host, launch, command, prompt, lock);
        if done.is_err() {
            self.settle(&id, false)?;
        }
        done
    }

    fn next_turn_elsewhere(
        &self,
        host: &dyn Host,
        mut old: Launch,
        ask: &Ask,
        lock: File,
    ) -> Outcome {
        old.say_where_next(ask);
        let mut launch = Launch::new(host.name(), ask)?;
        launch.said.clone_from(&old.said);
        launch.ask.text += &old.handed_on();
        old.status = Status::Ended;
        self.records.save(&old)?;
        self.records.save(&launch)?;
        let command = host.start(&launch);
        let prompt = launch.prompt();
        self.run(host, launch, command, prompt, lock)
    }

    pub fn last_report(&self, run: &str, phase: &str) -> Result<Option<String>, String> {
        let there = |launch: &Launch| {
            launch.ask.run.as_deref() == Some(run) && launch.ask.phase.as_deref() == Some(phase)
        };
        let launches = self.records.readable()?.filter(there);
        let last = launches.max_by_key(|launch| launch.started);
        Ok(last.and_then(|launch| launch.result))
    }

    pub(super) fn keep_turn(&self, host: &dyn Host, mut launch: Launch, last: Event) -> Outcome {
        let reason = match last {
            Event::Finished(result) => {
                launch.result = Some(result.clone());
                launch.said = None;
                launch.turn = launch.turn.map(|turn| turn + 1);
                self.records.save(&launch)?;
                self.settle(&launch.id, true)?;
                return Ok(result);
            }
            Event::Failed(reason) => reason,
            _ => format!("{} ended with no result", launch.host),
        };
        let found = self.find_session(host, &mut launch);
        let next = if found.is_ok() && launch.session.is_none() {
            launch.status = Status::Failed;
            "It saved no session, so there is nothing to carry on.".to_string()
        } else {
            format!("Carry it on with: {}", resume_command(&launch))
        };
        self.records.save(&launch)?;
        found?;
        Err(format!("{reason}\n{next}").into())
    }
}
