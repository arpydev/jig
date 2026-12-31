use super::routes::Reply;
use std::io::{self, Read, Write as _};
use std::net::{Shutdown, TcpListener, TcpStream};
use std::sync::Arc;
use std::thread;
use std::time::{Duration, Instant};

const AT_ONCE: usize = 64;
const PATIENCE: Duration = Duration::from_secs(5);
const LINGER: Duration = Duration::from_secs(1);
const HEAD_LIMIT: usize = 32 * 1024;
const BODY_LIMIT: usize = 64 * 1024;
const POLICY: &str = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; \
                      img-src 'self'; font-src 'self'; connect-src 'self'; base-uri 'none'; \
                      form-action 'none'; frame-ancestors 'none'";

pub struct Head<'a> {
    pub method: &'a str,
    pub url: &'a str,
    headers: &'a [httparse::Header<'a>],
}

impl<'a> Head<'a> {
    pub fn values(&self, name: &str) -> Vec<&'a str> {
        self.headers
            .iter()
            .filter(|header| header.name.eq_ignore_ascii_case(name))
            .map(|header| std::str::from_utf8(header.value).unwrap_or("\u{fffd}"))
            .collect()
    }
}

pub struct Body<'a> {
    early: Vec<u8>,
    stream: &'a mut TcpStream,
    until: Instant,
}

impl Body<'_> {
    pub fn read(&mut self, head: &Head) -> Result<Vec<u8>, Reply> {
        let cut = || Reply::text(400, "The request has no whole body.\n".to_string());
        let declared = head.values("Content-Length");
        let length = declared.first().and_then(|length| length.parse().ok());
        let length: usize = length.ok_or_else(cut)?;
        if length > BODY_LIMIT {
            return Err(Reply::text(413, "The words are too long.\n".to_string()));
        }
        let mut body = std::mem::take(&mut self.early);
        let mut chunk = [0u8; 4096];
        while body.len() < length {
            let read = read_by(self.stream, &mut chunk, self.until);
            let read = read.ok().filter(|n| *n > 0).ok_or_else(cut)?;
            body.extend_from_slice(&chunk[..read]);
        }
        body.truncate(length);
        Ok(body)
    }
}

type Answer = dyn Fn(&Head, &mut Body) -> Reply;

pub fn serve<F>(listener: &TcpListener, answer: F) -> !
where
    F: Fn(&Head, &mut Body) -> Reply + Send + Sync + 'static,
{
    let answer = Arc::new(answer);
    loop {
        let Ok((stream, _)) = listener.accept() else {
            thread::sleep(Duration::from_millis(50));
            continue;
        };
        if Arc::strong_count(&answer) > AT_ONCE {
            continue;
        }
        let answer = Arc::clone(&answer);
        let _ = thread::Builder::new().spawn(move || converse(stream, &*answer));
    }
}

fn converse(mut stream: TcpStream, answer: &Answer) {
    let Some(reply) = read_request(&mut stream, answer) else {
        return;
    };
    if stream.set_write_timeout(Some(PATIENCE)).is_ok() && send(&mut stream, reply).is_ok() {
        close_without_losing_the_reply(stream);
    }
}

fn read_request(stream: &mut TcpStream, answer: &Answer) -> Option<Reply> {
    let until = Instant::now() + PATIENCE;
    let mut head = Vec::new();
    let mut chunk = [0u8; 4096];
    while head.len() < HEAD_LIMIT {
        let read = read_by(stream, &mut chunk, until).ok().filter(|n| *n > 0)?;
        head.extend_from_slice(&chunk[..read]);
        let mut headers = [httparse::EMPTY_HEADER; 64];
        let mut request = httparse::Request::new(&mut headers);
        match request.parse(&head) {
            Ok(httparse::Status::Complete(end)) => {
                let asked = Head {
                    method: request.method?,
                    url: request.path?,
                    headers: request.headers,
                };
                let mut body = Body {
                    early: head[end..].to_vec(),
                    stream,
                    until,
                };
                return Some(answer(&asked, &mut body));
            }
            Ok(httparse::Status::Partial) => {}
            Err(httparse::Error::TooManyHeaders) => break,
            Err(_) => return None,
        }
    }
    Some(Reply::text(431, "The request is too large.\n".to_string()))
}

fn read_by(stream: &mut TcpStream, into: &mut [u8], until: Instant) -> io::Result<usize> {
    let left = until.saturating_duration_since(Instant::now());
    stream.set_read_timeout(Some(left))?;
    stream.read(into)
}

fn send(stream: &mut TcpStream, reply: Reply) -> io::Result<()> {
    let mut head = Vec::new();
    write!(
        head,
        "HTTP/1.1 {} \r\nContent-Length: {}\r\nConnection: close\r\n",
        reply.status,
        reply.body.len()
    )?;
    let fixed = [
        ("Cache-Control", "no-store"),
        ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "no-referrer"),
        ("Content-Security-Policy", POLICY),
    ];
    let fixed = fixed.map(|(name, value)| (name, value.to_string()));
    for (name, value) in fixed.into_iter().chain(reply.headers) {
        write!(head, "{name}: {value}\r\n")?;
    }
    head.extend_from_slice(b"\r\n");
    stream.write_all(&head)?;
    stream.write_all(&reply.body)
}

fn close_without_losing_the_reply(mut stream: TcpStream) {
    if stream.shutdown(Shutdown::Write).is_err() {
        return;
    }
    let until = Instant::now() + LINGER;
    let mut unread = [0u8; 4096];
    for _ in 0..32 {
        if !matches!(read_by(&mut stream, &mut unread, until), Ok(1..)) {
            return;
        }
    }
}
