use super::process::Process;
use super::record::Status;
use super::{resume_command, Event, Host, Launch, Launcher, Mode, Reader, CANCELLED};
use crate::cli::{Failure, Outcome};
use std::fs::File;
use std::io::{BufRead as _, BufReader, Write as _};
use std::process::{Child, ChildStdout, Command, ExitStatus, Stdio};

fn stop(child: &mut Child, launch: &Launch, problem: String) -> Outcome {
    let _ = child.kill().and_then(|()| child.wait());
    fail(launch, problem)
}

fn tell(launch: &Launch, event: &Event) {
    if launch.ask.mode == Mode::Unattended {
        event.deliver(&launch.id);
    }
}

fn fail(launch: &Launch, problem: String) -> Outcome {
    tell(launch, &Event::Failed(problem.clone()));
    Err(problem.into())
}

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
        self.opened.replace(Some(launch.id.clone()));
        let piped = launch.ask.mode != Mode::Interactive;
        for known in self.roster {
            command.env_remove(known.session_variable());
        }
        command
            .env_remove("JIG_SESSION_ID")
            .current_dir(&launch.ask.worktree);
        if piped {
            command.stdin(Stdio::piped()).stdout(Stdio::piped());
            tell(&launch, &Event::Launched(host.name()));
        }
        let mut child = match command.spawn() {
            Ok(child) => child,
            Err(e) => {
                if launch.session.is_none() {
                    launch.status = Status::Failed;
                }
                let saved = self.records.save(&launch);
                let problem = format!("{} could not be started: {e}", host.name());
                return fail(&launch, saved.err().unwrap_or(problem));
            }
        };
        launch.process = Some(Process::of(child.id()));
        if let Err(problem) = self.records.save(&launch) {
            return stop(&mut child, &launch, problem);
        }
        drop(lock);
        if piped {
            self.follow(host, launch, child, prompt)
        } else {
            self.attend(host, launch, child)
        }
    }

    fn attend(&self, host: &dyn Host, mut launch: Launch, mut child: Child) -> Outcome {
        let status = self.wait(host, &launch, &mut child);
        let status = status.map_err(|e| e.to_string())?;
        self.find_session(host, &mut launch)?;
        let next = if launch.session.is_none() {
            launch.status = Status::Failed;
            "It saved no session, so there is nothing to reopen.".to_string()
        } else {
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

    pub(super) fn find_session(&self, host: &dyn Host, launch: &mut Launch) -> Result<(), String> {
        if launch.session.is_none() && !host.sessions(launch)?.is_empty() {
            launch.session = Some(self.known_session(host, launch)?);
        }
        Ok(())
    }

    fn heed(
        &self,
        host: &dyn Host,
        launch: &mut Launch,
        child: &mut Child,
        prompt: String,
    ) -> Result<Option<Event>, String> {
        if host.input_line(launch, &prompt).is_some() {
            let streams = child.stdin.take().zip(child.stdout.take());
            let said = streams.map(|streams| self.converse(host, streams, &prompt, launch));
            return Ok(said.transpose()?.flatten());
        }
        feed(child, prompt);
        let output = child.stdout.take();
        let relayed = output.map(|output| self.relay(output, &mut host.reader(), launch));
        Ok(relayed.transpose()?.flatten())
    }

    fn follow(
        &self,
        host: &dyn Host,
        mut launch: Launch,
        mut child: Child,
        prompt: String,
    ) -> Outcome {
        let last = match self.heed(host, &mut launch, &mut child, prompt) {
            Ok(last) => last,
            Err(problem) => return stop(&mut child, &launch, problem),
        };
        let status = child.wait().map_err(|e| e.to_string())?;
        let last = last.unwrap_or_else(|| {
            Event::Failed(format!("{} ended with no result ({status})", launch.host))
        });
        if launch.ask.mode == Mode::Background {
            return self.keep_turn(host, launch, last);
        }
        self.deliver(host, launch, last)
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
                    tell(launch, &event);
                }
            }
        }
        Ok(last)
    }

    pub(super) fn deliver(&self, host: &dyn Host, mut launch: Launch, last: Event) -> Outcome {
        let reported = launch.session.is_some();
        let mut search = Ok(());
        if let Event::Finished(result) = &last {
            launch.result = Some(result.clone());
            self.records.save(&launch)?;
        } else {
            search = self.find_session(host, &mut launch);
        }
        let to_continue = search.is_err() || launch.session.is_some() != reported;
        if last.deliver(&launch.id) && !to_continue {
            launch.status = if reported {
                Status::Ended
            } else {
                Status::Failed
            };
        }
        self.records.save(&launch)?;
        match last {
            Event::Failed(reason) if launch.session.is_none() => {
                let unresolved = search.err().map(|problem| format!("\n{problem}"));
                Err((reason + &unresolved.unwrap_or_default()).into())
            }
            Event::Failed(reason) => {
                Err(format!("{reason}\nContinue it with: {}", resume_command(&launch)).into())
            }
            _ => Ok(String::new()),
        }
    }
}
