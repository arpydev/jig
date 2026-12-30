use regex::Regex;
use std::sync::LazyLock;

const PUNCTUATION: &str = "();<>|&\n";
const BLANK: &str = " \t\r";
const QUOTES: &str = "'\"";

static HEREDOC: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r#"<<-?\s*['"]?(\w+)['"]?"#).unwrap());
static BETWEEN: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"&&|\|\||;|\||\n").unwrap());
static ASSIGNED: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^(\w+=\S*\s+)+").unwrap());

pub fn segments(command: &str) -> Vec<&str> {
    BETWEEN
        .split(command)
        .filter_map(|part| {
            let part = part.trim().trim_start_matches('(').trim();
            let start = ASSIGNED.find(part).map_or(0, |found| found.end());
            (start < part.len()).then(|| &part[start..])
        })
        .collect()
}

pub fn without_heredocs(command: &str) -> String {
    let mut out = Vec::new();
    let mut terminator: Option<String> = None;
    for line in command.split('\n') {
        if let Some(end) = &terminator {
            if line.trim() == end {
                terminator = None;
            }
            continue;
        }
        out.push(line);
        terminator = HEREDOC.captures(line).map(|found| found[1].to_string());
    }
    out.join("\n")
}

#[derive(Clone, Copy)]
enum State {
    Between,
    Word,
    Punctuation,
    Quoted(char),
    Escaped(Option<char>),
}

struct Lexer {
    state: State,
    token: String,
    quoted: bool,
    tokens: Vec<String>,
}

fn in_a_word(c: char) -> bool {
    c.is_ascii_alphanumeric()
        || "_~-./*?=".contains(c)
        || matches!(c, '\u{c0}'..='\u{ff}' if c != '\u{d7}' && c != '\u{f7}')
}

impl Lexer {
    fn end(&mut self) {
        if !self.token.is_empty() || self.quoted {
            self.tokens.push(std::mem::take(&mut self.token));
        }
        self.quoted = false;
        self.state = State::Between;
    }

    fn start(&mut self, c: char) {
        if BLANK.contains(c) {
            self.end();
        } else if c == '\\' {
            self.state = State::Escaped(None);
        } else if QUOTES.contains(c) {
            self.state = State::Quoted(c);
        } else {
            self.token.push(c);
            self.state = if PUNCTUATION.contains(c) {
                State::Punctuation
            } else {
                State::Word
            };
            if !in_a_word(c) && !PUNCTUATION.contains(c) {
                self.end();
            }
        }
    }

    fn word(&mut self, c: char) {
        if c == '\\' {
            self.state = State::Escaped(None);
        } else if QUOTES.contains(c) {
            self.state = State::Quoted(c);
        } else if in_a_word(c) {
            self.token.push(c);
        } else {
            self.end();
            if !BLANK.contains(c) {
                self.start(c);
            }
        }
    }

    fn punctuation(&mut self, c: char) {
        if PUNCTUATION.contains(c) {
            self.token.push(c);
            return;
        }
        self.end();
        if !BLANK.contains(c) {
            self.start(c);
        }
    }

    fn inside(&mut self, quote: char, c: char) {
        self.quoted = true;
        if c == quote {
            self.state = State::Word;
        } else if c == '\\' && quote == '"' {
            self.state = State::Escaped(Some(quote));
        } else {
            self.token.push(c);
        }
    }

    fn escaped(&mut self, quote: Option<char>, c: char) {
        if quote.is_some_and(|quote| c != '\\' && c != quote) {
            self.token.push('\\');
        }
        self.token.push(c);
        self.state = quote.map_or(State::Word, State::Quoted);
    }

    fn feed(&mut self, c: char) {
        match self.state {
            State::Between => self.start(c),
            State::Word => self.word(c),
            State::Punctuation => self.punctuation(c),
            State::Quoted(quote) => self.inside(quote, c),
            State::Escaped(quote) => self.escaped(quote, c),
        }
    }
}

pub fn tokens(command: &str) -> Vec<String> {
    closed_tokens(command)
        .unwrap_or_else(|| command.split_whitespace().map(str::to_string).collect())
}

pub fn closed_tokens(command: &str) -> Option<Vec<String>> {
    let mut lexer = Lexer {
        state: State::Between,
        token: String::new(),
        quoted: false,
        tokens: Vec::new(),
    };
    for c in without_heredocs(command).chars() {
        lexer.feed(c);
    }
    if matches!(lexer.state, State::Quoted(_) | State::Escaped(_)) {
        return None;
    }
    lexer.end();
    Some(lexer.tokens)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_command_splits_as_python_shlex_split_it() {
        for (command, expected) in [
            ("python3 -c 'a b'", vec!["python3", "-c", "a b"]),
            ("a$B;\nc", vec!["a", "$", "B", ";\n", "c"]),
            (r#"x "a\"\b" '' \ y"#, vec!["x", r#"a"\b"#, "", " y"]),
            ("echo 'open  now", vec!["echo", "'open", "now"]),
        ] {
            assert_eq!(tokens(command), expected, "{command}");
        }
    }
}
