mod checks;
mod routes;
mod server;

use crate::cli::{say, Command, Failure, Outcome};
use crate::repo;
use checks::Gate;
use routes::{Reply, Site};
use server::Head;
use std::net::TcpListener;
use std::os::unix::process::CommandExt as _;
use std::path::Path;
use std::process::Stdio;
use std::sync::{Mutex, PoisonError};

pub const COMMAND: Command = Command {
    name: "ui",
    args: "",
    about: "Serves the project's page to this machine only, until you stop it with Ctrl-C.",
    run,
};

fn run(cwd: &Path, args: &[String]) -> Outcome {
    if !args.is_empty() {
        return Err(Failure::Usage);
    }
    let main = repo::main_checkout(cwd)
        .ok_or_else(|| format!("not a git repository: {}", cwd.display()))?;
    let site = Site::new(
        main.file_name()
            .unwrap_or_default()
            .to_string_lossy()
            .into(),
    );
    let listener = TcpListener::bind("127.0.0.1:0").map_err(|e| format!("can't listen: {e}"))?;
    let port = listener
        .local_addr()
        .map_err(|e| format!("no port: {e}"))?
        .port();
    let gate = Gate::new(port)?;
    let link = format!(
        "http://127.0.0.1:{port}{}?code={}",
        site.home(),
        gate.code()
    );
    say(&format!("jig ui: {link}\n{}", site.note()))?;
    open(&link);
    let gate = Mutex::new(gate);
    server::serve(&listener, move |head| answer(head, &gate, &site))
}

fn answer(head: &Head, gate: &Mutex<Gate>, site: &Site) -> Reply {
    let asked = checks::Asked {
        method: head.method,
        url: head.url,
        host: head.values("Host"),
        origin: head.values("Origin"),
        cookie: head.values("Cookie"),
        fetched_from: head.values("Sec-Fetch-Site"),
    };
    let refused = gate
        .lock()
        .unwrap_or_else(PoisonError::into_inner)
        .check(&asked);
    refused.unwrap_or_else(|| site.reply(path(asked.url)))
}

fn path(url: &str) -> &str {
    url.split_once('?').map_or(url, |(path, _)| path)
}

fn open(link: &str) {
    let program = std::env::var_os("BROWSER")
        .filter(|program| !program.is_empty())
        .unwrap_or_else(|| {
            if cfg!(target_os = "macos") {
                "open".into()
            } else {
                "xdg-open".into()
            }
        });
    let failed = || eprintln!("Couldn't open a browser: open the link above yourself.");
    let opened = std::process::Command::new(program)
        .arg(link)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .process_group(0)
        .spawn();
    match opened {
        Ok(mut child) => {
            std::thread::spawn(move || {
                if !child.wait().is_ok_and(|status| status.success()) {
                    failed();
                }
            });
        }
        Err(_) => failed(),
    }
}
