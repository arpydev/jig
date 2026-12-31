use super::actions::Actions;
use super::server::{Body, Head};
use super::words::Words;
use super::{conversation, roadmap, runs};
use crate::launch::Hosts;
use crate::transition::HostRules;
use std::fmt::Write as _;
use std::path::PathBuf;

mod page {
    include!(concat!(env!("OUT_DIR"), "/page.rs"));
}

const BUILD: &str = "The page isn't built into this jig. In Jig's checkout, run \
                     `cd ui && npm ci && npm run build`, then `cargo build --release`.";

type Files = &'static [(&'static str, &'static [u8])];
type Route = (&'static str, fn(&Site) -> Reply);

const ROUTES: &[Route] = &[
    ("", Site::shell),
    ("components", Site::shell),
    ("roadmap", Site::shell),
    ("roadmap.json", Site::roadmap),
    ("runs", Site::shell),
    ("runs.json", Site::runs),
];

const TYPES: &[(&str, &str)] = &[
    (".html", "text/html; charset=utf-8"),
    (".js", "text/javascript; charset=utf-8"),
    (".css", "text/css; charset=utf-8"),
    (".svg", "image/svg+xml"),
    (".woff2", "font/woff2"),
];

pub struct Reply {
    pub status: u16,
    pub headers: Vec<(&'static str, String)>,
    pub body: Vec<u8>,
}

impl Reply {
    fn new(status: u16, kind: &str, body: Vec<u8>) -> Reply {
        Reply {
            status,
            headers: vec![("Content-Type", kind.to_string())],
            body,
        }
    }

    pub fn json(body: Vec<u8>) -> Reply {
        Reply::new(200, "application/json", body)
    }

    pub fn text(status: u16, body: String) -> Reply {
        Reply::new(status, "text/plain; charset=utf-8", body.into_bytes())
    }

    fn html(status: u16, body: &str) -> Reply {
        let page = format!(
            "<!doctype html><html lang=\"en\"><meta charset=\"utf-8\"><title>jig</title>\
             <main><p>{body}</p></main></html>"
        );
        Reply::new(status, TYPES[0].1, page.into_bytes())
    }
}

fn encoded(text: &str) -> String {
    let mut out = String::new();
    for byte in text.bytes() {
        if byte.is_ascii_alphanumeric() || b"-._~".contains(&byte) {
            out.push(char::from(byte));
        } else {
            let _ = write!(out, "%{byte:02X}");
        }
    }
    out
}

fn decoded(text: &str) -> String {
    let mut parts = text.split('%');
    let mut out = parts.next().unwrap_or_default().as_bytes().to_vec();
    for part in parts {
        let pair = part
            .get(..2)
            .and_then(|hex| u8::from_str_radix(hex, 16).ok());
        match pair {
            Some(byte) => {
                out.push(byte);
                out.extend_from_slice(&part.as_bytes()[2..]);
            }
            None => out.extend_from_slice(format!("%{part}").as_bytes()),
        }
    }
    String::from_utf8_lossy(&out).into_owned()
}

fn escaped(text: &str) -> String {
    text.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
}

fn event_named(address: &str) -> Option<&str> {
    let event = address.strip_prefix("after/")?.strip_suffix(".json")?;
    (!event.is_empty() && !event.contains('/')).then_some(event)
}

fn acted_on(path: &str) -> Option<(&str, &str, &str)> {
    let (project, rest) = path.strip_prefix("/p/")?.split_once('/')?;
    let (run, action) = rest.strip_prefix("runs/")?.split_once('/')?;
    let known = matches!(action, "resume" | "words");
    (known && !run.is_empty()).then_some((project, run, action))
}

pub fn is_action(path: &str) -> bool {
    acted_on(path).is_some()
}

pub struct Site {
    actions: Actions,
    project: String,
    checkout: PathBuf,
    files: Files,
    roster: &'static Hosts,
    rules: &'static HostRules,
}

impl Site {
    pub fn new(checkout: PathBuf, roster: &'static Hosts, rules: &'static HostRules) -> Site {
        let name = checkout.file_name().unwrap_or_default();
        Site {
            actions: Actions::default(),
            project: name.to_string_lossy().into(),
            checkout,
            files: page::FILES,
            roster,
            rules,
        }
    }

    fn words<'a>(&'a self, run: &'a str) -> Words<'a> {
        Words {
            roster: self.roster,
            rules: self.rules,
            checkout: &self.checkout,
            actions: &self.actions,
            run,
        }
    }

    fn roadmap(&self) -> Reply {
        roadmap::read("gh".as_ref(), &self.checkout)
    }

    fn runs(&self) -> Reply {
        runs::list(&self.checkout)
    }

    pub fn act(&self, path: &str, head: &Head, body: &mut Body) -> Reply {
        let asked = acted_on(path).filter(|(project, ..)| decoded(project) == self.project);
        match asked {
            Some((_, run, "resume")) => self.actions.resume(&self.checkout, &decoded(run)),
            Some((_, run, _)) => match body.read(head) {
                Ok(sent) => self.words(&decoded(run)).send(&sent),
                Err(refused) => refused,
            },
            None => missing(),
        }
    }

    fn run_page(&self, address: &str) -> Reply {
        match address.split_once('/') {
            None if !address.is_empty() => self.shell(),
            Some((run, "status.json")) => runs::one(&self.checkout, &decoded(run)),
            Some((run, "action.json")) => self.actions.status(&self.checkout, &decoded(run)),
            Some((run, "words.json")) => self.words(&decoded(run)).state(),
            Some((run, "sessions.json")) => {
                conversation::sessions(self.roster, &self.checkout, &decoded(run))
            }
            Some((run, rest)) => match rest.strip_prefix("sessions/") {
                Some(session) => self.session_page(&decoded(run), session),
                None => missing(),
            },
            None => missing(),
        }
    }

    fn session_page(&self, run: &str, address: &str) -> Reply {
        let read = |session: &str, after: Option<&str>| {
            conversation::session(self.roster, &self.checkout, run, &decoded(session), after)
        };
        if let Some((session, rest)) = address.split_once('/') {
            return event_named(rest).map_or_else(missing, |event| {
                read(session, Some(decoded(event).as_str()))
            });
        }
        match address.strip_suffix(".json") {
            _ if address.is_empty() => missing(),
            Some(session) => read(session, None),
            None => self.shell(),
        }
    }

    pub fn home(&self) -> String {
        format!("/p/{}/", encoded(&self.project))
    }

    pub fn note(&self) -> String {
        let build = if self.file("/index.html").is_none() {
            format!("{BUILD}\n")
        } else {
            String::new()
        };
        format!("{build}Stop it with Ctrl-C.\n")
    }

    pub fn reply(&self, path: &str) -> Reply {
        if let Some(rest) = path.strip_prefix("/p/") {
            return self.project_page(rest);
        }
        match self.file(path) {
            Some(body) if path.starts_with("/assets/") => {
                Reply::new(200, kind(path), body.to_vec())
            }
            _ => missing(),
        }
    }

    fn project_page(&self, rest: &str) -> Reply {
        let (project, page) = rest.split_once('/').unwrap_or((rest, ""));
        let project = decoded(project);
        if project != self.project {
            let body = format!(
                "{} is not served here. This page serves <a href=\"{}\">{}</a>.",
                escaped(&project),
                self.home(),
                escaped(&self.project)
            );
            return Reply::html(404, &body);
        }
        if let Some(address) = page.strip_prefix("runs/") {
            return self.run_page(address);
        }
        ROUTES
            .iter()
            .find(|(name, _)| *name == page)
            .map_or_else(missing, |(_, reply)| reply(self))
    }

    fn shell(&self) -> Reply {
        match self.file("/index.html") {
            Some(body) => Reply::new(200, TYPES[0].1, body.to_vec()),
            None => Reply::html(503, &escaped(BUILD)),
        }
    }

    fn file(&self, path: &str) -> Option<&'static [u8]> {
        self.files
            .iter()
            .find(|(name, _)| *name == path)
            .map(|(_, body)| *body)
    }
}

fn kind(path: &str) -> &'static str {
    TYPES
        .iter()
        .find(|(ending, _)| path.ends_with(ending))
        .map_or("application/octet-stream", |(_, kind)| kind)
}

fn missing() -> Reply {
    Reply::text(404, "No such page.\n".to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    const BUILT: Files = &[("/index.html", b"the page"), ("/assets/a.js", b"code")];

    static NO_RULES: HostRules = HostRules {
        usual: "",
        stops_at_review: "",
        why_it_stops: "",
        model: |_| "",
        stage_ended: |_, _| (),
    };

    fn site(files: Files) -> Site {
        Site {
            actions: Actions::default(),
            project: "shop".to_string(),
            checkout: PathBuf::new(),
            roster: &[],
            rules: &NO_RULES,
            files,
        }
    }

    #[test]
    fn a_built_page_is_served_with_its_assets() {
        let shown = site(BUILT).reply("/p/shop/components");
        assert_eq!((shown.status, shown.body), (200, b"the page".to_vec()));
        let asset = site(BUILT).reply("/assets/a.js");
        assert_eq!((asset.status, asset.body), (200, b"code".to_vec()));
        assert_eq!(site(BUILT).reply("/index.html").status, 404);
        assert!(!site(BUILT).note().contains("npm run build"));
    }

    #[test]
    fn a_jig_built_without_the_page_says_how_to_build_it() {
        let shown = site(&[]).reply("/p/shop/");
        assert_eq!(shown.status, 503);
        assert!(String::from_utf8_lossy(&shown.body).contains("npm run build"));
        assert!(site(&[]).note().contains("npm run build"));
    }
}
