use super::{has_terminal, Host, Launcher};
use crate::cli::Failure;
use std::io::{stderr, stdin, Write as _};
use std::os::unix::fs::PermissionsExt as _;

const CANCELLED: u8 = 130;

fn installed(host: &dyn Host) -> bool {
    std::env::var_os("PATH").is_some_and(|path| {
        std::env::split_paths(&path).any(|folder| {
            folder
                .join(host.name())
                .metadata()
                .is_ok_and(|file| file.is_file() && file.permissions().mode() & 0o111 != 0)
        })
    })
}

pub fn check_installed(host: &dyn Host) -> Result<(), String> {
    if installed(host) {
        return Ok(());
    }
    Err(format!(
        "{} is not installed, or not on PATH. Nothing was started, and no other host was tried.",
        host.name()
    ))
}

fn choices(roster: &[&dyn Host]) -> String {
    let flags: Vec<String> = roster
        .iter()
        .map(|host| format!("--host {}", host.name()))
        .collect();
    flags.join(" or ")
}

fn ask(roster: &[&'static dyn Host]) -> Result<&'static dyn Host, Failure> {
    let list: Vec<String> = roster
        .iter()
        .enumerate()
        .map(|(i, host)| format!("{}. {}", i + 1, host.name()))
        .collect();
    loop {
        eprint!("Which host? {}. Enter cancels: ", list.join(", "));
        let _ = stderr().flush();
        let mut line = String::new();
        stdin().read_line(&mut line).map_err(|e| e.to_string())?;
        let answer = line.trim();
        if answer.is_empty() {
            let message = "Cancelled: nothing was started.".to_string();
            return Err(Failure::Stopped(CANCELLED, message));
        }
        let mut numbered = roster.iter().enumerate();
        let chosen = numbered.find(|(i, h)| answer == h.name() || answer == (i + 1).to_string());
        if let Some((_, host)) = chosen {
            return Ok(*host);
        }
    }
}

impl Launcher {
    pub(super) fn host(&self, name: &str) -> Result<&'static dyn Host, String> {
        self.roster
            .iter()
            .copied()
            .find(|host| host.name() == name)
            .ok_or_else(|| format!("'{name}' is not a host: use {}", choices(self.roster)))
    }

    pub(super) fn choose(
        &self,
        named: Option<&str>,
        usual: Option<&str>,
    ) -> Result<&'static dyn Host, Failure> {
        if let Some(name) = named.or(usual) {
            let host = self.host(name)?;
            check_installed(host)?;
            return Ok(host);
        }
        let ready: Vec<&'static dyn Host> = self
            .roster
            .iter()
            .copied()
            .filter(|host| installed(*host))
            .collect();
        match ready[..] {
            [] => Err(format!("no host is installed: use {}", choices(self.roster)).into()),
            [only] => Ok(only),
            _ if has_terminal() => ask(&ready),
            _ => Err(format!("more than one host is installed: add {}", choices(&ready)).into()),
        }
    }

    pub fn current(
        &self,
        named: Option<&str>,
    ) -> Result<Option<(&'static dyn Host, String)>, String> {
        let sessions: Vec<(&'static dyn Host, String)> = self
            .roster
            .iter()
            .filter(|host| named.is_none_or(|name| name == host.name()))
            .filter_map(|host| {
                let session = std::env::var(host.session_variable()).ok()?;
                (!session.is_empty()).then_some((*host, session))
            })
            .collect();
        if sessions.len() > 1 {
            let roster: Vec<&dyn Host> = sessions.iter().map(|(host, _)| *host).collect();
            return Err(format!(
                "this session belongs to more than one host: add {}",
                choices(&roster)
            ));
        }
        Ok(sessions.into_iter().next())
    }
}
