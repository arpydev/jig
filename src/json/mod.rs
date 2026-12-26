use serde_json::Value;
use std::iter::Peekable;
use std::str::Chars;

const DEEPEST: usize = 100;
const LOST: &str = "\\ufffd";

struct Repair<'a> {
    rest: Peekable<Chars<'a>>,
    out: String,
}

impl Repair<'_> {
    fn unit(&mut self) -> Option<(String, u32)> {
        let digits: String = self.rest.clone().take(4).collect();
        let unit = u32::from_str_radix(&digits, 16)
            .ok()
            .filter(|_| digits.len() == 4)?;
        self.rest.by_ref().take(4).for_each(drop);
        Some((digits, unit))
    }

    fn paired(&mut self) -> Option<String> {
        let mut ahead = self.rest.clone();
        if ahead.next() != Some('\\') || ahead.next() != Some('u') {
            return None;
        }
        let digits: String = ahead.take(4).collect();
        let unit = u32::from_str_radix(&digits, 16).ok()?;
        (0xDC00..=0xDFFF).contains(&unit).then(|| {
            self.rest.by_ref().take(6).for_each(drop);
            format!("\\u{digits}")
        })
    }

    fn escape(&mut self) {
        let Some(next) = self.rest.next() else {
            return self.out.push('\\');
        };
        let unit = (next == 'u').then(|| self.unit()).flatten();
        let Some((digits, unit)) = unit else {
            self.out.push('\\');
            return self.out.push(next);
        };
        let written = format!("\\u{digits}");
        match unit {
            0xD800..=0xDBFF => match self.paired() {
                Some(low) => self.out.push_str(&(written + &low)),
                None => self.out.push_str(LOST),
            },
            0xDC00..=0xDFFF => self.out.push_str(LOST),
            _ => self.out.push_str(&written),
        }
    }

    fn string(&mut self) {
        self.out.push('"');
        while let Some(next) = self.rest.next() {
            match next {
                '\\' => self.escape(),
                '"' => return self.out.push('"'),
                other => self.out.push(other),
            }
        }
    }

    fn skip_container(&mut self) {
        let kept = self.out.len();
        let mut open = 1;
        while open > 0 {
            match self.rest.next() {
                Some('"') => self.string(),
                Some('[' | '{') => open += 1,
                Some(']' | '}') => open -= 1,
                Some(_) => {}
                None => break,
            }
        }
        self.out.truncate(kept);
        self.out.push_str("null");
    }

    fn number_word(&mut self, first: char) {
        let word = if first == 'N' { "aN" } else { "nfinity" };
        let ahead: String = self.rest.clone().take(word.len()).collect();
        if ahead != word {
            return self.out.push(first);
        }
        self.rest.by_ref().take(word.len()).for_each(drop);
        if self.out.ends_with('-') {
            self.out.pop();
        }
        self.out.push_str("null");
    }

    fn all(mut self) -> String {
        let mut depth = 0;
        while let Some(next) = self.rest.next() {
            match next {
                '"' => self.string(),
                '[' | '{' if depth == DEEPEST => self.skip_container(),
                '[' | '{' => {
                    depth += 1;
                    self.out.push(next);
                }
                ']' | '}' => {
                    depth = depth.saturating_sub(1);
                    self.out.push(next);
                }
                'N' | 'I' => self.number_word(next),
                other => self.out.push(other),
            }
        }
        self.out
    }
}

pub fn read(text: &str) -> serde_json::Result<Value> {
    serde_json::from_str(text).or_else(|_| {
        let repair = Repair {
            rest: text.chars().peekable(),
            out: String::with_capacity(text.len()),
        };
        serde_json::from_str(&repair.all())
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn what_python_writes_and_serde_refuses_is_still_read() {
        for (text, value) in [
            (r#"["\ud83d", "\udce9x"]"#, json!(["\u{fffd}", "\u{fffd}x"])),
            (
                r#"["\ud83d\ude00", "\ud83d"]"#,
                json!(["\u{1f600}", "\u{fffd}"]),
            ),
            (
                r#"[NaN, -Infinity, Infinity, "NaN"]"#,
                json!([null, null, null, "NaN"]),
            ),
        ] {
            assert_eq!(read(text).unwrap(), value, "{text}");
        }
        let deep = "[".repeat(200) + &"]".repeat(200);
        assert!(read(&deep).is_ok());
        for broken in ["{", "[Nope]", r#""\ud8"#] {
            assert!(read(broken).is_err(), "{broken}");
        }
    }
}
