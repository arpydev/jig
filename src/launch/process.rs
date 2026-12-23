use std::fs;
use std::process::{Command, Stdio};

const BOOT: &str = "/proc/sys/kernel/random/boot_id";
const NAMESPACE: &str = "/proc/self/ns/pid";

const START_TIME: usize = 19;

#[derive(Debug, Clone, PartialEq)]
pub struct Process {
    pub pid: u32,
    pub started: Option<String>,
    pub boot: Option<String>,
    pub namespace: Option<String>,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum State {
    Running,
    Stopped,
    OutOfSight,
}

fn linux_start(pid: u32) -> Option<String> {
    let stat = fs::read_to_string(format!("/proc/{pid}/stat")).ok()?;
    let (_, after_name) = stat.rsplit_once(')')?;
    let ticks = after_name.split_whitespace().nth(START_TIME)?;
    Some(ticks.to_string())
}

fn ps_start(pid: u32) -> Option<String> {
    let output = Command::new("ps")
        .args(["-o", "lstart=", "-p", &pid.to_string()])
        .env("LC_ALL", "C")
        .env("TZ", "UTC")
        .output()
        .ok()?;
    let started = String::from_utf8_lossy(&output.stdout).trim().to_string();
    (!started.is_empty()).then_some(started)
}

fn start_of(pid: u32) -> Option<String> {
    linux_start(pid).or_else(|| ps_start(pid))
}

fn exists(pid: u32) -> bool {
    Command::new("kill")
        .args(["-0", &pid.to_string()])
        .stderr(Stdio::null())
        .status()
        .map_or(true, |status| status.success())
}

fn differ(saved: Option<&String>, now: Option<&String>) -> bool {
    saved.is_some() && now.is_some() && saved != now
}

impl Process {
    pub fn of(pid: u32) -> Process {
        Process {
            pid,
            started: start_of(pid),
            boot: fs::read_to_string(BOOT)
                .ok()
                .map(|id| id.trim().to_string()),
            namespace: fs::read_link(NAMESPACE)
                .ok()
                .map(|link| link.to_string_lossy().into_owned()),
        }
    }

    pub fn state(&self) -> State {
        let now = Process::of(self.pid);
        if differ(self.boot.as_ref(), now.boot.as_ref()) {
            State::Stopped
        } else if differ(self.namespace.as_ref(), now.namespace.as_ref()) {
            State::OutOfSight
        } else if differ(self.started.as_ref(), now.started.as_ref()) || !exists(self.pid) {
            State::Stopped
        } else {
            State::Running
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ps_tells_two_processes_apart_where_there_is_no_proc() {
        let mine = ps_start(std::process::id());
        assert!(mine.is_some());
        assert_ne!(mine, ps_start(1));
        assert_eq!(ps_start(u32::MAX), None);
    }
}
