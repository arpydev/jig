mod actions;
mod checks;
mod conversation;
mod roadmap;
mod routes;
mod runs;
mod server;
mod words;

use crate::cli::{say, Failure, Outcome};
use crate::launch::Hosts;
use crate::repo;
use crate::transition::HostRules;
use checks::Gate;
use routes::{Reply, Site};
use server::{Body, Head};
use std::net::TcpListener;
use std::os::unix::process::CommandExt as _;
use std::path::Path;
use std::process::Stdio;
use std::sync::{Mutex, PoisonError};

pub const ABOUT: &str =
    "Serves the project's page to this machine only, until you stop it with Ctrl-C.";

pub fn run(
    roster: &'static Hosts,
    rules: &'static HostRules,
    cwd: &Path,
    args: &[String],
) -> Outcome {
    if !args.is_empty() {
        return Err(Failure::Usage);
    }
    let set = |name: &&str| std::env::var_os(name).is_some_and(|value| !value.is_empty());
    let mut variables = roster.iter().map(|host| host.session_variable());
    if let Some(variable) = variables.find(set) {
        return Err(format!(
            "jig ui is for the developer, and {variable} is set, so an agent is running this. Run it in your own terminal."
        )
        .into());
    }
    let main = repo::main_checkout(cwd)
        .ok_or_else(|| format!("not a git repository: {}", cwd.display()))?;
    let site = Site::new(main, roster, rules);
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
    server::serve(&listener, move |head, body| {
        answer(head, body, &gate, &site)
    })
}

fn answer(head: &Head, body: &mut Body, gate: &Mutex<Gate>, site: &Site) -> Reply {
    let asked = checks::Asked {
        method: head.method,
        url: head.url,
        host: head.values("Host"),
        origin: head.values("Origin"),
        cookie: head.values("Cookie"),
        fetched_from: head.values("Sec-Fetch-Site"),
        action_key: head.values("Jig-Action-Key"),
    };
    let refused = gate
        .lock()
        .unwrap_or_else(PoisonError::into_inner)
        .check(&asked);
    refused.unwrap_or_else(|| match asked.method {
        "POST" => site.act(path(asked.url), head, body),
        _ => site.reply(path(asked.url)),
    })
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
