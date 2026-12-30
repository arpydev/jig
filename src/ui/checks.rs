use super::routes::{self, Reply};
use std::fs::File;
use std::io::Read as _;

pub struct Asked<'a> {
    pub method: &'a str,
    pub url: &'a str,
    pub host: Vec<&'a str>,
    pub origin: Vec<&'a str>,
    pub cookie: Vec<&'a str>,
    pub fetched_from: Vec<&'a str>,
    pub action_key: Vec<&'a str>,
}

pub struct Gate {
    host: String,
    cookie: String,
    key: String,
    action_key: String,
    code: String,
    spent: bool,
}

fn secret() -> Result<String, String> {
    let mut bytes = [0u8; 16];
    File::open("/dev/urandom")
        .and_then(|mut file| file.read_exact(&mut bytes))
        .map_err(|e| format!("can't make a key: {e}"))?;
    Ok(format!("{:032x}", u128::from_be_bytes(bytes)))
}

fn refused(status: u16, why: &str) -> Reply {
    Reply::text(status, format!("{why}\n"))
}

impl Gate {
    pub fn new(port: u16) -> Result<Gate, String> {
        Ok(Gate {
            host: format!("127.0.0.1:{port}"),
            cookie: format!("jig_key_{port}"),
            key: secret()?,
            action_key: secret()?,
            code: secret()?,
            spent: false,
        })
    }

    pub fn code(&self) -> &str {
        &self.code
    }

    pub fn check(&mut self, asked: &Asked) -> Option<Reply> {
        let own = format!("http://{}", self.host);
        let elsewhere = asked.origin.iter().any(|o| *o != own)
            || asked
                .fetched_from
                .iter()
                .any(|site| !matches!(*site, "same-origin" | "none"));
        if asked.host != [self.host.as_str()] || elsewhere {
            return Some(refused(403, "jig ui answers only its own address."));
        }
        match asked.method {
            "GET" => self.reads(asked),
            "POST" if routes::is_action(asked.url) => self.acts(asked),
            _ => Some(refused(405, "jig ui has no such action.")),
        }
    }

    fn reads(&mut self, asked: &Asked) -> Option<Reply> {
        if self.holds_key(&asked.cookie) {
            return None;
        }
        Some(
            self.swap(asked.url)
                .unwrap_or_else(|| self.locked(asked.url)),
        )
    }

    fn acts(&self, asked: &Asked) -> Option<Reply> {
        let keyed = asked.action_key == [self.action_key.as_str()];
        if keyed && self.holds_key(&asked.cookie) {
            return None;
        }
        Some(refused(
            403,
            "An action needs the page `jig ui` opened: run `jig ui` again and use the link it prints.",
        ))
    }

    fn locked(&self, url: &str) -> Reply {
        let used = self.spent && url.ends_with(&format!("?code={}", self.code));
        let warned = if used {
            " If you didn't open it yourself, stop `jig ui`."
        } else {
            ""
        };
        refused(
            403,
            &format!(
                "Open the link `jig ui` printed. It works once: run `jig ui` again for a new one.{warned}"
            ),
        )
    }

    fn holds_key(&self, cookies: &[&str]) -> bool {
        let wanted = format!("{}={}", self.cookie, self.key);
        cookies
            .iter()
            .flat_map(|line| line.split(';'))
            .any(|pair| pair.trim() == wanted)
    }

    fn swap(&mut self, url: &str) -> Option<Reply> {
        let (path, query) = url.split_once('?')?;
        let code = query.strip_prefix("code=")?;
        if self.spent || code != self.code || !path.starts_with("/p/") {
            return None;
        }
        self.spent = true;
        let cookie = format!(
            "{}={}; Path=/; HttpOnly; SameSite=Strict",
            self.cookie, self.key
        );
        let mut reply = Reply::text(303, String::new());
        let opened = format!("{path}#key={}", self.action_key);
        reply.headers.push(("Location", opened));
        reply.headers.push(("Set-Cookie", cookie));
        Some(reply)
    }
}
