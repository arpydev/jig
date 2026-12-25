use std::fs;
use std::path::PathBuf;

fn home_of(user: &str) -> Option<String> {
    if user.is_empty() {
        return std::env::var("HOME").ok();
    }
    let accounts = fs::read_to_string("/etc/passwd").unwrap_or_default();
    let listed = accounts.lines().find_map(|line| {
        let mut fields = line.split(':');
        (fields.next() == Some(user))
            .then(|| fields.nth(4))
            .flatten()
    });
    let calling = std::env::var("USER").is_ok_and(|name| name == user);
    listed
        .map(ToString::to_string)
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
