mod choose;
mod command;
mod event;
mod options;
mod record;
mod session;

pub use command::{run, ABOUT, ARGS};
pub use event::{Action, Event};
pub use options::parse;
pub use record::Launch;

use crate::cli::{Failure, Outcome};
use crate::repo::Settings;
use record::{Records, Status};
use std::io::{stdin, stdout, IsTerminal as _};
use std::path::PathBuf;
use std::process::Command;

const LONGEST: usize = 100_000;

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Mode {
    Interactive,
    Unattended,
}

const MODES: [(Mode, &str); 2] = [
    (Mode::Interactive, "interactive"),
    (Mode::Unattended, "unattended"),
];

#[derive(Debug, Clone, PartialEq)]
pub struct Ask {
    pub mode: Mode,
    pub role: String,
    pub run: Option<String>,
    pub worktree: PathBuf,
    pub text: String,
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
    fn resume(&self, mode: Mode, session: &str) -> Command;
    fn sessions(&self, launch: &Launch) -> Result<Vec<String>, String>;
    fn reader(&self) -> Reader;
}

const CANCELLED: u8 = 130;

pub type Hosts = [&'static dyn Host];

pub struct Launcher {
    roster: &'static Hosts,
    records: Records,
}

pub fn has_terminal() -> bool {
    stdin().is_terminal() && stdout().is_terminal()
}

impl Launcher {
    pub fn new(roster: &'static Hosts, settings: &Settings) -> Result<Launcher, String> {
        let records = Records::new(&settings.run_data()?);
        Ok(Launcher { roster, records })
    }

    pub fn join(&self, host: &dyn Host, session: String, ask: &Ask) -> Outcome {
        let mut launch = Launch::new(host.name(), ask)?;
        launch.status = Status::Joined;
        launch.session = Some(session);
        if let Err(problem) = self.records.save(&launch) {
            eprintln!(
                "This grill was not saved, so it can't be reopened from a terminal: {problem}"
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
        let host = match self.records.unfinished(ask, named)? {
            Some(launch) => self.host(&launch.host)?,
            None => self.choose(named, usual)?,
        };
        let lock = self.records.lock()?;
        if let Some(launch) = self.records.unfinished(ask, Some(host.name()))? {
            eprintln!(
                "Launch {} already covers this, so nothing new was started.",
                launch.id
            );
            if launch.ask.text != ask.text {
                return Err(format!(
                    "its brief is different, and its reply never arrived. Take that first: {}",
                    resume_command(&launch)
                )
                .into());
            }
            return self.reopen(host, launch, lock);
        }
        let launch = Launch::new(host.name(), ask)?;
        self.records.save(&launch)?;
        let command = host.start(&launch);
        let prompt = launch.prompt();
        self.run(host, launch, command, prompt, lock)
    }

    pub fn resume(&self, id: &str, mode: Mode) -> Outcome {
        let lock = self.records.lock()?;
        let launch = self.records.load(id)?;
        if launch.ask.mode != mode {
            let command = resume_command(&launch);
            return Err(format!("launch {id} is reopened with `{command}`").into());
        }
        check_terminal(mode)?;
        self.reopen(self.host(&launch.host)?, launch, lock)
    }

    fn reopen(&self, host: &dyn Host, mut launch: Launch, lock: std::fs::File) -> Outcome {
        if let Some(result) = launch.result.clone() {
            return self.deliver(host, launch, Event::Finished(result));
        }
        let still_running = launch.pid.filter(|pid| is_running(*pid));
        if let Some(pid) = still_running.filter(|_| launch.status == Status::Launched) {
            return Err(format!(
                "launch {} is still running on {} (process {pid}): finish there, or stop it and ask again",
                launch.id, launch.host
            )
            .into());
        }
        let session = self.known_session(host, &launch)?;
        choose::check_installed(host)?;
        eprintln!("Reopening session {session} on {}.", launch.host);
        launch.status = Status::Launched;
        let command = host.resume(launch.ask.mode, &session);
        launch.session = Some(session);
        let again = format!(
            "{}\nYour last reply didn't arrive, or the session stopped early. Finish the brief if it isn't finished, don't repeat anything already done, and end with the whole result.",
            launch.marker()
        );
        self.run(host, launch, command, again, lock)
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
    if mode == Mode::Unattended || has_terminal() {
        return Ok(());
    }
    Err("this opens a host in your terminal, and there is no terminal here. Run it in one, or from a running session without naming another host".to_string().into())
}

fn resume_command(launch: &Launch) -> String {
    let command = match launch.ask.mode {
        Mode::Interactive => "grill",
        Mode::Unattended => "launch",
    };
    format!("jig {command} --resume {}", launch.id)
}

fn is_running(pid: u32) -> bool {
    Command::new("kill")
        .args(["-0", &pid.to_string()])
        .stderr(std::process::Stdio::null())
        .status()
        .map_or(true, |status| status.success())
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
        fn resume(&self, _: Mode, _: &str) -> Command {
            Command::new("false")
        }
        fn sessions(&self, _: &Launch) -> Result<Vec<String>, String> {
            Ok(Vec::new())
        }
        fn reader(&self) -> Reader {
            Box::new(|_| Vec::new())
        }
    }

    #[test]
    fn a_launch_is_saved_before_its_host_is_asked_to_start() {
        let folder = scratch("launch first");
        *FOLDER.lock().unwrap() = Some(folder.clone());
        let launcher = Launcher {
            roster: &[&Fake],
            records: Records::new(&folder),
        };
        let ask = Ask {
            mode: Mode::Unattended,
            role: "tester".to_string(),
            run: None,
            worktree: folder,
            text: "go".to_string(),
        };
        assert!(launcher.start(&ask, Some("sh"), None).is_err());
    }
}
