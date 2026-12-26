use crate::pack::kill_group;
use std::io::{BufRead as _, BufReader, Write as _};
use std::os::unix::process::CommandExt as _;
use std::path::Path;
use std::process::{Child, Command, Stdio};
use std::sync::mpsc::{channel, Receiver, RecvTimeoutError};
use std::thread;
use std::time::{Duration, Instant};

const LIMIT: Duration = Duration::from_secs(8);

pub fn deadline() -> Instant {
    Instant::now() + LIMIT
}

fn spoken(child: &mut Child) -> Option<Receiver<String>> {
    let out = child.stdout.take()?;
    let (send, lines) = channel();
    thread::spawn(move || {
        for line in BufReader::new(out).lines().map_while(Result::ok) {
            if send.send(line).is_err() {
                break;
            }
        }
    });
    Some(lines)
}

fn heard(
    lines: &Receiver<String>,
    deadline: Instant,
    mut take: impl FnMut(&str) -> Option<bool>,
) -> Option<&'static str> {
    loop {
        let left = deadline.saturating_duration_since(Instant::now());
        let line = match lines.recv_timeout(left) {
            Ok(line) => line,
            Err(RecvTimeoutError::Timeout) => return Some("TimedOut"),
            Err(RecvTimeoutError::Disconnected) => return Some("Stopped"),
        };
        match take(&line) {
            Some(true) => return None,
            Some(false) => {}
            None => return Some("Garbled"),
        }
    }
}

pub fn run(
    script: &Path,
    args: &[&str],
    input: String,
    until: Instant,
    take: impl FnMut(&str) -> Option<bool>,
) -> Result<(), &'static str> {
    let mut child = Command::new("python3")
        .arg("-I")
        .arg(script)
        .args(args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .process_group(0)
        .spawn()
        .map_err(|_| "Missing")?;
    if let Some(mut stdin) = child.stdin.take() {
        thread::spawn(move || stdin.write_all(input.as_bytes()));
    }
    let failed = spoken(&mut child).map_or(Some("Stopped"), |lines| heard(&lines, until, take));
    if failed.is_some() {
        kill_group(child.id());
    }
    let _ = child.kill();
    let _ = child.wait();
    failed.map_or(Ok(()), Err)
}
