use std::io::{ErrorKind, Read, Write as _};
use std::os::unix::process::{CommandExt as _, ExitStatusExt as _};
use std::process::{Child, Command, ExitStatus, Stdio};
use std::sync::mpsc::{channel, Receiver, RecvTimeoutError};
use std::thread;
use std::time::{Duration, Instant};

const OUTPUT_LIMIT: usize = 64 * 1024;
const DIAGNOSTICS_LIMIT: usize = 4 * 1024;
const POLL: Duration = Duration::from_millis(5);
const LAST_WORDS: Duration = Duration::from_millis(500);

pub struct Ended {
    pub output: Result<Vec<u8>, String>,
    pub diagnostics: String,
}

fn in_background<T: Send + 'static>(work: impl FnOnce() -> T + Send + 'static) -> Receiver<T> {
    let (sender, receiver) = channel();
    thread::spawn(move || sender.send(work()));
    receiver
}

fn one_past_the_limit(stream: impl Read) -> Vec<u8> {
    let mut bytes = Vec::new();
    let _ = stream.take(OUTPUT_LIMIT as u64 + 1).read_to_end(&mut bytes);
    bytes
}

fn tail(mut stream: impl Read) -> Vec<u8> {
    let mut kept = Vec::new();
    let mut chunk = [0; DIAGNOSTICS_LIMIT];
    while let Ok(n @ 1..) = stream.read(&mut chunk) {
        kept.extend_from_slice(&chunk[..n]);
        kept.drain(..kept.len().saturating_sub(DIAGNOSTICS_LIMIT));
    }
    kept
}

fn printable(bytes: &[u8]) -> String {
    String::from_utf8_lossy(bytes)
        .chars()
        .filter(|c| !c.is_control() || matches!(c, '\n' | '\t'))
        .collect()
}

fn left(deadline: Instant) -> Duration {
    deadline.saturating_duration_since(Instant::now())
}

fn exit_problem(status: ExitStatus) -> Option<String> {
    if let Some(signal) = status.signal() {
        return Some(format!("stopped by signal {signal}"));
    }
    (!status.success()).then(|| format!("exited with code {}", status.code().unwrap_or(-1)))
}

pub fn kill_group(leader: u32) {
    let _ = Command::new("kill")
        .args(["-KILL", "--", &format!("-{leader}")])
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status();
}

fn start(command: &mut Command) -> Result<Child, String> {
    let spawned = command
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .process_group(0)
        .spawn();
    spawned.map_err(|e| {
        let program = command.get_program().to_string_lossy();
        match e.kind() {
            ErrorKind::NotFound => {
                format!("can't start {program}: it, or the interpreter it names, was not found")
            }
            _ => format!("can't start {program}: {e}"),
        }
    })
}

struct Running {
    child: Child,
    stdout: Receiver<Vec<u8>>,
    stderr: Receiver<Vec<u8>>,
    diagnostics: Vec<u8>,
}

impl Running {
    fn new(mut child: Child, input: &str) -> Running {
        if let Some(mut stdin) = child.stdin.take() {
            let _ = stdin.write_all(input.as_bytes());
        }
        let stdout = child.stdout.take();
        let stderr = child.stderr.take();
        Running {
            child,
            stdout: in_background(move || stdout.map_or_default(one_past_the_limit)),
            stderr: in_background(move || stderr.map_or_default(tail)),
            diagnostics: Vec::new(),
        }
    }

    fn exit_by(&mut self, deadline: Instant) -> Option<ExitStatus> {
        loop {
            if let Ok(Some(status)) = self.child.try_wait() {
                return Some(status);
            }
            if left(deadline).is_zero() {
                return None;
            }
            thread::sleep(POLL);
        }
    }

    fn finish(&mut self, limit: Duration) -> Result<(Vec<u8>, ExitStatus), String> {
        let deadline = Instant::now() + limit;
        let seconds = limit.as_secs();
        let plural = if seconds == 1 { "" } else { "s" };
        let late = || format!("timed out after {seconds} second{plural}");
        let output = self
            .stdout
            .recv_timeout(left(deadline))
            .map_err(|_| late())?;
        if output.len() > OUTPUT_LIMIT {
            return Err("printed more than 64 KB".to_string());
        }
        self.diagnostics = self
            .stderr
            .recv_timeout(left(deadline))
            .map_err(|_| late())?;
        let status = self.exit_by(deadline).ok_or_else(late)?;
        Ok((output, status))
    }

    fn stop_with_children(&mut self, why: &str) -> String {
        kill_group(self.child.id());
        let _ = self.child.kill();
        let _ = self.child.wait();
        let last_words = self.stderr.recv_timeout(LAST_WORDS);
        let output = self.stdout.recv_timeout(LAST_WORDS);
        let still_open = [last_words.as_ref().err(), output.as_ref().err()]
            .contains(&Some(&RecvTimeoutError::Timeout));
        if let Ok(bytes) = last_words {
            self.diagnostics = bytes;
        }
        if still_open {
            format!("{why}, and a process it started may still be running")
        } else {
            why.to_string()
        }
    }
}

pub fn run(command: &mut Command, input: &str, limit: Duration) -> Ended {
    let mut running = match start(command) {
        Ok(child) => Running::new(child, input),
        Err(why) => {
            return Ended {
                output: Err(why),
                diagnostics: String::new(),
            }
        }
    };
    let output = match running.finish(limit) {
        Ok((output, status)) => exit_problem(status).map_or(Ok(output), Err),
        Err(why) => Err(running.stop_with_children(&why)),
    };
    Ended {
        output,
        diagnostics: printable(&running.diagnostics),
    }
}
