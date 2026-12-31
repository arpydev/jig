mod again;
mod background;
mod choose;
mod closing;
mod command;
mod event;
mod options;
mod process;
mod record;
mod session;
mod stream;
mod words;

pub use again::{InRun, Session, INTERRUPTED};
pub use background::Turn;
pub use command::{run, ABOUT, ARGS};
pub use event::{Action, Event};
pub use options::parse;
pub use record::{wrote_brief, Launch};
pub use words::{given, said_on_page, Delivery, Message};

use crate::cli::{Failure, Outcome};
use crate::events;
use crate::repo::Settings;
use process::State;
use record::{Records, Status};
use std::cell::RefCell;
use std::io::{stdin, stdout, IsTerminal as _};
use std::path::PathBuf;
use std::process::Command;

const LONGEST: usize = 100_000;
pub const STAGE: &str = "implement";

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Mode {
    Interactive,
    Unattended,
    Background,
}

const MODES: [(Mode, &str); 3] = [
    (Mode::Interactive, "interactive"),
    (Mode::Unattended, "unattended"),
    (Mode::Background, "background"),
];

#[derive(Debug, Clone, PartialEq)]
pub struct Ask {
    pub mode: Mode,
    pub role: String,
    pub run: Option<String>,
    pub worktree: PathBuf,
    pub text: String,
    pub model: Option<String>,
    pub phase: Option<String>,
    pub auto: bool,
}

impl Ask {
    fn same_assignment(&self, other: &Ask) -> bool {
        let same =
            (&self.role, &self.run, &self.worktree) == (&other.role, &other.run, &other.worktree);
        let same_text = self.mode == Mode::Unattended || self.text == other.text;
        self.mode == other.mode && same && same_text
    }
}

pub type Reader = Box<dyn FnMut(&str) -> Vec<Event>>;

pub trait Host: Sync {
    fn name(&self) -> &'static str;
    fn session_variable(&self) -> &'static str;
    fn start(&self, launch: &Launch) -> Command;
    fn resume(&self, launch: &Launch, session: &str, say: Option<&str>) -> Command;
    fn works_in_background(&self) -> bool;
    fn input_line(&self, _launch: &Launch, _text: &str) -> Option<String> {
        None
    }
    fn sessions(&self, launch: &Launch) -> Result<Vec<String>, String>;
    fn reader(&self) -> Reader;
    fn events(&self, session: &str, position: &dyn Fn(&str) -> u64) -> Vec<events::Batch>;
}

const CANCELLED: u8 = 130;

pub type Hosts = [&'static dyn Host];

pub struct Launcher {
    roster: &'static Hosts,
    records: Records,
    opened: RefCell<Option<String>>,
}

pub fn has_terminal() -> bool {
    stdin().is_terminal() && stdout().is_terminal()
}

impl Launcher {
    pub fn new(roster: &'static Hosts, settings: &Settings) -> Result<Launcher, String> {
        let records = Records::new(&settings.run_data()?);
        let opened = RefCell::default();
        Ok(Launcher {
            roster,
            records,
            opened,
        })
    }

    pub fn join(&self, host: &dyn Host, session: String, ask: &Ask) -> Outcome {
        let mut launch = Launch::new(host.name(), ask)?;
        launch.status = Status::Joined;
        launch.session = Some(session);
        if let Err(problem) = self.records.save(&launch) {
            eprintln!(
                "This launch was not saved, so it can't be reopened from a terminal: {problem}"
            );
        }
        Ok(launch.prompt() + "\n")
    }

    pub fn start(&self, ask: &Ask, named: Option<&str>, usual: Option<&str>) -> Outcome {
        if ask.text.len() > LONGEST {
            return Err(format!(
                "that is too long to hand over ({} bytes, up to {LONGEST}): save it to a file and name the file",
                ask.text.len()
            )
            .into());
        }
        check_terminal(ask.mode)?;
        self.records.report_unreadable()?;
        let host = match self.records.unfinished(ask, named)? {
            Some(launch) => self.host(&launch.host)?,
            None => self.choose(named, usual)?,
        };
        let lock = self.records.lock()?;
        if let Some(launch) = self.records.unfinished(ask, Some(host.name()))? {
            if launch.ask.text != ask.text {
                return Err(self.other_brief(&launch).into());
            }
            eprintln!(
                "Launch {} already covers this, so nothing new was started.",
                launch.id
            );
            return self.reopen(host, launch, lock, None);
        }
        let mut launch = Launch::new(host.name(), ask)?;
        self.records.save(&launch)?;
        launch.turn_ended = self.turn_ended_file(&launch);
        let command = host.start(&launch);
        let prompt = launch.prompt();
        self.run(host, launch, command, prompt, lock)
    }

    pub fn resume(&self, id: &str, mode: Mode, role: Option<&str>) -> Outcome {
        let lock = self.records.lock()?;
        let launch = self.records.load(id)?;
        if launch.ask.mode != mode || role.is_some_and(|role| role != launch.ask.role) {
            return Err(another_command(&launch).into());
        }
        check_terminal(mode)?;
        self.reopen(self.host(&launch.host)?, launch, lock, None)
    }

    fn reopen(
        &self,
        host: &dyn Host,
        mut launch: Launch,
        lock: std::fs::File,
        say: Option<&str>,
    ) -> Outcome {
        if let Some(result) = launch.result.clone() {
            return self.deliver(host, launch, Event::Finished(result));
        }
        if let Some(busy) = self.busy(&launch) {
            return Err(format!("launch {} {busy}", launch.id).into());
        }
        let session = self.known_session(host, &launch)?;
        choose::check_installed(host)?;
        eprintln!("Reopening session {session} on {}.", launch.host);
        launch.status = Status::Launched;
        launch.turn_ended = self.turn_ended_file(&launch);
        let command = host.resume(&launch, &session, say);
        launch.session = Some(session);
        let again = format!(
            "{}\nYour last reply didn't arrive, or the session stopped early. Finish the brief if it isn't finished, don't repeat anything already done, and end with the whole result.",
            launch.marker()
        );
        self.run(host, launch, command, again, lock)
    }

    pub fn busy(&self, launch: &Launch) -> Option<String> {
        let process = launch.process.as_ref()?;
        let host = &launch.host;
        if launch.status != Status::Launched || launch.result.is_some() {
            return None;
        }
        match process.state() {
            State::Stopped => None,
            State::Running => Some(format!(
                "is still running on {host} (process {}). Finish there, or stop it, then ask again",
                process.pid
            )),
            State::OutOfSight => Some(format!(
                "was started on {host} in another sandbox, so it may still be running. Check there; once it has stopped, delete {} to start again",
                self.records.path(&launch.id).display()
            )),
        }
    }

    fn other_brief(&self, launch: &Launch) -> String {
        let state = self.busy(launch).unwrap_or_else(|| {
            let resume = resume_command(launch);
            format!("never delivered its reply. Take that first: {resume}")
        });
        format!(
            "nothing was started: launch {} has the same run, role and worktree but a different brief, and {state}",
            launch.id
        )
    }

    fn known_session(&self, host: &dyn Host, launch: &Launch) -> Result<String, String> {
        if let Some(session) = &launch.session {
            return Ok(session.clone());
        }
        let mut sessions = host.sessions(launch)?;
        if let (1, Some(session)) = (sessions.len(), sessions.pop()) {
            return Ok(session);
        }
        let found = match sessions.len() {
            0 => "no session".to_string(),
            left => format!("{} sessions", left + 1),
        };
        Err(format!(
            "launch {} is unresolved: {} has {found} for it. Nothing was started. Look in {} for a session that begins \"{}\"; to start again anyway, delete {}",
            launch.id,
            launch.host,
            launch.host,
            launch.marker(),
            self.records.path(&launch.id).display()
        ))
    }
}

fn check_terminal(mode: Mode) -> Result<(), Failure> {
    if mode != Mode::Interactive || has_terminal() {
        return Ok(());
    }
    Err("this opens a host in your terminal, and there is no terminal here. Run it in one, or from a running session without naming another host".to_string().into())
}

fn resume_command(launch: &Launch) -> String {
    let (ask, id) = (&launch.ask, &launch.id);
    match (ask.mode, &ask.run, ask.role.as_str()) {
        (Mode::Background, Some(run), _) => format!("jig implement {run}"),
        (Mode::Unattended, _, _) => format!("jig launch --resume {id}"),
        (_, Some(run), _) => format!("jig resume {run}"),
        (_, None, "spec") => format!("jig spec {id}"),
        (_, None, command) => format!("jig {command} --resume {id}"),
    }
}

pub fn another_command(launch: &Launch) -> String {
    let command = resume_command(launch);
    format!("launch {} is reopened with `{command}`", launch.id)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::repo::testing::scratch;
    use std::sync::Mutex;

    static FOLDER: Mutex<Option<PathBuf>> = Mutex::new(None);

    struct Fake;

    impl Host for Fake {
        fn name(&self) -> &'static str {
            "sh"
        }
        fn session_variable(&self) -> &'static str {
            "FAKE_SESSION"
        }
        fn start(&self, launch: &Launch) -> Command {
            let folder = FOLDER.lock().unwrap().clone().unwrap();
            let saved = Records::new(&folder).load(&launch.id).unwrap();
            assert_eq!(saved.status, Status::Launched);
            Command::new("true")
        }
        fn works_in_background(&self) -> bool {
            false
        }
        fn resume(&self, _: &Launch, _: &str, _: Option<&str>) -> Command {
            Command::new("false")
        }
        fn sessions(&self, _: &Launch) -> Result<Vec<String>, String> {
            Ok(Vec::new())
        }
        fn reader(&self) -> Reader {
            Box::new(|_| Vec::new())
        }
        fn events(&self, _: &str, _: &dyn Fn(&str) -> u64) -> Vec<events::Batch> {
            Vec::new()
        }
    }

    #[test]
    fn a_launch_is_saved_before_its_host_is_asked_to_start() {
        let folder = scratch("launch first");
        *FOLDER.lock().unwrap() = Some(folder.clone());
        let launcher = Launcher {
            roster: &[&Fake],
            records: Records::new(&folder),
            opened: RefCell::default(),
        };
        let ask = Ask {
            mode: Mode::Unattended,
            role: "tester".to_string(),
            run: None,
            worktree: folder,
            text: "go".to_string(),
            model: None,
            phase: None,
            auto: false,
        };
        assert!(launcher.start(&ask, Some("sh"), None).is_err());
    }
}
