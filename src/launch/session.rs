use super::record::Status;
use super::{resume_command, Event, Host, Launch, Launcher, Mode, Reader};
use crate::cli::{Failure, Outcome};
use std::fs::File;
use std::io::{BufRead as _, BufReader, Write as _};
use std::process::{Child, ChildStdout, Command, ExitStatus, Stdio};

const CANCELLED: u8 = 130;

fn feed(child: &mut Child, prompt: String) {
    if let Some(mut stdin) = child.stdin.take() {
        std::thread::spawn(move || stdin.write_all(prompt.as_bytes()));
    }
}

fn exit_code(status: ExitStatus) -> u8 {
    status
        .code()
        .map_or(CANCELLED, |code| u8::try_from(code).unwrap_or(1))
}

impl Launcher {
    pub(super) fn run(
        &self,
        host: &dyn Host,
        mut launch: Launch,
        mut command: Command,
        prompt: String,
        lock: File,
    ) -> Outcome {
        let unattended = launch.ask.mode == Mode::Unattended;
        for known in self.roster {
            command.env_remove(known.session_variable());
        }
        command
            .env_remove("JIG_SESSION_ID")
            .current_dir(&launch.ask.worktree);
        if unattended {
            command.stdin(Stdio::piped()).stdout(Stdio::piped());
            Event::Launched(host.name()).deliver(&launch.id);
        }
        let mut child = match command.spawn() {
            Ok(child) => child,
            Err(e) => {
                if launch.session.is_none() {
                    launch.status = Status::Failed;
                }
                self.records.save(&launch)?;
                return Err(format!("{} could not be started: {e}", host.name()).into());
            }
        };
        launch.pid = Some(child.id());
        if let Err(problem) = self.records.save(&launch) {
            let _ = child.kill().and_then(|()| child.wait());
            return Err(problem.into());
        }
        drop(lock);
        if unattended {
            feed(&mut child, prompt);
            self.follow(host.reader(), launch, child)
        } else {
            self.attend(host, launch, child)
        }
    }

    fn attend(&self, host: &dyn Host, mut launch: Launch, mut child: Child) -> Outcome {
        let status = child.wait().map_err(|e| e.to_string())?;
        let next = if launch.session.is_none() && host.sessions(&launch)?.is_empty() {
            launch.status = Status::Failed;
            "It saved no session, so there is nothing to reopen.".to_string()
        } else {
            launch.session = Some(self.known_session(host, &launch)?);
            launch.status = Status::Ended;
            format!("Reopen it with: {}", resume_command(&launch))
        };
        self.records.save(&launch)?;
        if status.success() {
            return Ok(format!(
                "The session on {} has closed. {next}\n",
                launch.host
            ));
        }
        Err(Failure::Stopped(
            exit_code(status),
            format!("{} stopped ({status}). {next}", launch.host),
        ))
    }

    fn follow(&self, mut reader: Reader, mut launch: Launch, mut child: Child) -> Outcome {
        let last = match child.stdout.take() {
            Some(output) => self.relay(output, &mut reader, &mut launch)?,
            None => None,
        };
        let status = child.wait().map_err(|e| e.to_string())?;
        let last = last.unwrap_or_else(|| {
            Event::Failed(format!("{} ended with no result ({status})", launch.host))
        });
        self.deliver(launch, last)
    }

    fn relay(
        &self,
        output: ChildStdout,
        reader: &mut Reader,
        launch: &mut Launch,
    ) -> Result<Option<Event>, String> {
        let mut last = None;
        for line in BufReader::new(output).split(b'\n') {
            let line = line.map_err(|e| format!("can't read {}'s output: {e}", launch.host))?;
            for event in reader(&String::from_utf8_lossy(&line)) {
                if let Event::Session(id) = &event {
                    launch.session = Some(id.clone());
                    self.records.save(launch)?;
                }
                if matches!(event, Event::Finished(_) | Event::Failed(_)) {
                    last = Some(event);
                } else {
                    event.deliver(&launch.id);
                }
            }
        }
        Ok(last)
    }

    pub(super) fn deliver(&self, mut launch: Launch, last: Event) -> Outcome {
        if let Event::Finished(result) = &last {
            launch.result = Some(result.clone());
            self.records.save(&launch)?;
        }
        if last.deliver(&launch.id) {
            launch.status = if launch.session.is_some() {
                Status::Ended
            } else {
                Status::Failed
            };
        }
        self.records.save(&launch)?;
        match last {
            Event::Failed(reason) if launch.session.is_none() => Err(reason.into()),
            Event::Failed(reason) => {
                Err(format!("{reason}\nContinue it with: {}", resume_command(&launch)).into())
            }
            _ => Ok(String::new()),
        }
    }
}
