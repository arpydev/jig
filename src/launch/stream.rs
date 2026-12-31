use super::{Event, Host, Launch, Launcher, Reader};
use std::io::{BufRead as _, BufReader, Write as _};
use std::process::{ChildStdin, ChildStdout};
use std::sync::mpsc::{self, Receiver, RecvTimeoutError};
use std::time::Duration;

const LOOK_EVERY: Duration = Duration::from_millis(200);

struct Talk {
    input: Option<ChildStdin>,
    unread: Vec<(String, String)>,
    report: Vec<String>,
    last: Option<Event>,
    later_turn_open: bool,
}

const LATER_TURN_LOST: &str = "The turn that read your later words ended with no result";

fn write(input: &mut ChildStdin, line: &str) -> bool {
    writeln!(input, "{line}")
        .and_then(|()| input.flush())
        .is_ok()
}

fn lines_of(output: ChildStdout) -> Receiver<std::io::Result<Vec<u8>>> {
    let (send, lines) = mpsc::channel();
    std::thread::spawn(move || {
        for line in BufReader::new(output).split(b'\n') {
            if send.send(line).is_err() {
                break;
            }
        }
    });
    lines
}

impl Launcher {
    pub(super) fn converse(
        &self,
        host: &dyn Host,
        (mut input, output): (ChildStdin, ChildStdout),
        prompt: &str,
        launch: &mut Launch,
    ) -> Result<Option<Event>, String> {
        let lines = lines_of(output);
        if let Some(line) = host.input_line(launch, prompt) {
            write(&mut input, &line);
        }
        let mut talk = Talk {
            input: Some(input),
            unread: Vec::new(),
            report: Vec::new(),
            last: None,
            later_turn_open: false,
        };
        self.listen(host, &lines, launch, &mut talk)?;
        for (id, _) in &talk.unread {
            self.miss(id)?;
        }
        Ok(match talk.last {
            Some(Event::Finished(report)) if talk.later_turn_open => {
                Some(Event::Finished(format!("{report}\n\n{LATER_TURN_LOST}.")))
            }
            last => last,
        })
    }

    fn listen(
        &self,
        host: &dyn Host,
        lines: &Receiver<std::io::Result<Vec<u8>>>,
        launch: &mut Launch,
        talk: &mut Talk,
    ) -> Result<(), String> {
        let mut reader: Reader = host.reader();
        loop {
            self.pass_new(host, launch, talk)?;
            let line = match lines.recv_timeout(LOOK_EVERY) {
                Ok(line) => line,
                Err(RecvTimeoutError::Timeout) => continue,
                Err(RecvTimeoutError::Disconnected) => return Ok(()),
            };
            let line = line.map_err(|e| format!("can't read {}'s output: {e}", launch.host))?;
            for event in reader(&String::from_utf8_lossy(&line)) {
                self.hear(host, launch, talk, event)?;
            }
        }
    }

    fn pass_new(&self, host: &dyn Host, launch: &Launch, talk: &mut Talk) -> Result<(), String> {
        let Some(input) = talk.input.as_mut() else {
            return Ok(());
        };
        for message in self.sent_to(launch) {
            let text = format!("{}\n\n{}", launch.marker(), message.answer());
            let line = host.input_line(launch, &text);
            let Some(line) = line else {
                break;
            };
            self.pass_in(&message.id)?;
            talk.unread.push((message.id, text));
            if !write(input, &line) {
                break;
            }
        }
        Ok(())
    }

    fn hear(
        &self,
        host: &dyn Host,
        launch: &mut Launch,
        talk: &mut Talk,
        event: Event,
    ) -> Result<(), String> {
        match event {
            Event::Session(id) => {
                launch.session = Some(id);
                self.records.save(launch)?;
            }
            Event::Heard(text) => self.heard(talk, &text)?,
            Event::Finished(result) => {
                talk.report.push(result);
                talk.later_turn_open = false;
                talk.last = Some(Event::Finished(talk.report.join("\n\n")));
                self.pass_new(host, launch, talk)?;
                if talk.unread.is_empty() {
                    talk.input = None;
                }
            }
            Event::Failed(reason) => {
                talk.last = Some(match talk.last.take() {
                    Some(Event::Finished(report)) if talk.later_turn_open => {
                        Event::Finished(format!("{report}\n\n{LATER_TURN_LOST}: {reason}"))
                    }
                    _ => Event::Failed(reason),
                });
                talk.later_turn_open = false;
                talk.input = None;
            }
            _ => {}
        }
        Ok(())
    }

    fn heard(&self, talk: &mut Talk, text: &str) -> Result<(), String> {
        let Some(at) = talk.unread.iter().position(|(_, sent)| sent == text) else {
            return Ok(());
        };
        let (id, _) = talk.unread.remove(at);
        talk.later_turn_open |= matches!(talk.last, Some(Event::Finished(_)));
        self.read(&id)
    }
}
