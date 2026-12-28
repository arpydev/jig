mod checks;
mod routes;

use crate::cli::{say, Command, Failure, Outcome};
use crate::repo;
use checks::Gate;
use routes::{Reply, Site};
use std::io::Write as _;
use std::os::unix::process::CommandExt as _;
use std::path::Path;
use std::process::Stdio;
use tiny_http::{Header, Request, Response, Server};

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
    let server = Server::http("127.0.0.1:0").map_err(|e| format!("can't listen: {e}"))?;
    let port = server
        .server_addr()
        .to_ip()
        .ok_or_else(|| "no port".to_string())?
        .port();
    let mut gate = Gate::new(port)?;
    let link = format!(
        "http://127.0.0.1:{port}{}?code={}",
        site.home(),
        gate.code()
    );
    say(&format!("jig ui: {link}\n{}", site.note()))?;
    open(&link);
    stop_when_a_server_thread_dies();
    loop {
        let request = server
            .recv()
            .map_err(|e| format!("can't accept a connection: {e}"))?;
        answer(request, &mut gate, &site);
    }
}

fn stop_when_a_server_thread_dies() {
    std::panic::set_hook(Box::new(|panic| {
        let _ = writeln!(std::io::stderr(), "jig: can't accept a connection: {panic}");
        std::process::exit(1);
    }));
}

fn header<'a>(request: &'a Request, name: &'static str) -> Vec<&'a str> {
    request
        .headers()
        .iter()
        .filter(|header| header.field.equiv(name))
        .map(|header| header.value.as_str())
        .collect()
}

fn would_read_its_whole_body_when_dropped(request: &Request) -> bool {
    request.body_length().unwrap_or(0) > 0
}

fn answer(request: Request, gate: &mut Gate, site: &Site) {
    if would_read_its_whole_body_when_dropped(&request) {
        std::mem::forget(request);
        return;
    }
    let asked = checks::Asked {
        method: request.method().as_str(),
        url: request.url(),
        host: header(&request, "Host"),
        origin: header(&request, "Origin"),
        cookie: header(&request, "Cookie"),
        fetched_from: header(&request, "Sec-Fetch-Site"),
    };
    let reply = gate
        .check(&asked)
        .unwrap_or_else(|| site.reply(path(asked.url)));
    send(request, reply);
}

fn path(url: &str) -> &str {
    url.split_once('?').map_or(url, |(path, _)| path)
}

fn send(request: Request, reply: Reply) {
    let mut response = Response::from_data(reply.body).with_status_code(reply.status);
    let fixed = [
        ("Cache-Control", "no-store"),
        ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "no-referrer"),
        ("Content-Security-Policy", "frame-ancestors 'none'"),
    ];
    let fixed = fixed.map(|(name, value)| (name, value.to_string()));
    for (name, value) in fixed.into_iter().chain(reply.headers) {
        if let Ok(header) = Header::from_bytes(name, value) {
            response.add_header(header);
        }
    }
    let _ = request.respond(response);
}

fn open(link: &str) {
    let program = std::env::var_os("BROWSER").unwrap_or_else(|| {
        if cfg!(target_os = "macos") {
            "open".into()
        } else {
            "xdg-open".into()
        }
    });
    let opened = std::process::Command::new(program)
        .arg(link)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .process_group(0)
        .spawn();
    if let Ok(mut child) = opened {
        std::thread::spawn(move || child.wait());
    }
}
