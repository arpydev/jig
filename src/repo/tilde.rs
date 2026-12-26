use std::fs;
use std::path::PathBuf;
use std::process::Command;

fn listed_in_passwd(user: &str) -> Option<String> {
    let accounts = fs::read_to_string("/etc/passwd").ok()?;
    accounts.lines().find_map(|line| {
        let mut fields = line.split(':');
        (fields.next() == Some(user))
            .then(|| fields.nth(4))
            .flatten()
            .map(ToString::to_string)
    })
}

fn listed_in_macos_directory_services(user: &str) -> Option<String> {
    if !cfg!(target_os = "macos") {
        return None;
    }
    let found = Command::new("/usr/bin/dscacheutil")
        .args(["-q", "user", "-a", "name", user])
        .output()
        .ok()?;
    String::from_utf8_lossy(&found.stdout)
        .lines()
        .find_map(|line| line.strip_prefix("dir: ").map(ToString::to_string))
}

fn home_of(user: &str) -> Option<String> {
    if user.is_empty() {
        return std::env::var("HOME").ok();
    }
    let calling = std::env::var("USER").is_ok_and(|name| name == user);
    listed_in_passwd(user)
        .or_else(|| listed_in_macos_directory_services(user))
        .or_else(|| std::env::var("HOME").ok().filter(|_| calling))
}

pub fn expand_user(path: &str) -> PathBuf {
    let Some(named) = path.strip_prefix('~') else {
        return PathBuf::from(path);
    };
    let (user, rest) = named.split_once('/').unwrap_or((named, ""));
    match home_of(user) {
        Some(home) if rest.is_empty() => PathBuf::from(home),
        Some(home) => PathBuf::from(home).join(rest.trim_start_matches('/')),
        None => PathBuf::from(path),
    }
}
