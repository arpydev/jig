use serde_json::{json, Map, Value};

const VERSION: u64 = 1;
const FIELDS: [&str; 4] = ["version", "result", "summary", "details"];

#[derive(Clone, Copy)]
pub enum Verdict {
    Pass,
    Fail,
    NeedsDeveloper,
}

impl Verdict {
    const ALL: [Verdict; 3] = [Verdict::Pass, Verdict::Fail, Verdict::NeedsDeveloper];

    pub fn name(self) -> &'static str {
        match self {
            Verdict::Pass => "pass",
            Verdict::Fail => "fail",
            Verdict::NeedsDeveloper => "needs developer",
        }
    }
}

pub struct Answer {
    pub verdict: Verdict,
    pub summary: String,
    pub details: Vec<String>,
}

pub fn request(check: &str) -> String {
    json!({"version": VERSION, "check": check}).to_string()
}

fn line(value: &Value) -> Option<String> {
    let text = value.as_str()?;
    (!text.trim().is_empty() && !text.contains(char::is_control)).then(|| text.to_string())
}

fn check_version(fields: &Map<String, Value>) -> Result<(), String> {
    match fields.get("version") {
        None => Err("its answer has no version".to_string()),
        Some(version) if version.as_u64() == Some(VERSION) => Ok(()),
        Some(version) => Err(format!(
            "it answered in version {version}; this jig reads version {VERSION}"
        )),
    }
}

fn verdict(fields: &Map<String, Value>) -> Result<Verdict, String> {
    let result = fields.get("result").unwrap_or(&Value::Null);
    Verdict::ALL
        .into_iter()
        .find(|v| result.as_str() == Some(v.name()))
        .ok_or_else(|| {
            format!("`result` is {result}, not \"pass\", \"fail\" or \"needs developer\"")
        })
}

fn fields_written(json: &[u8]) -> usize {
    let (mut depth, mut fields) = (0, 0);
    let (mut quoted, mut escaped) = (false, false);
    for byte in json {
        match byte {
            _ if escaped => escaped = false,
            b'\\' => escaped = true,
            b'"' => quoted = !quoted,
            _ if quoted => {}
            b'{' | b'[' => depth += 1,
            b'}' | b']' => depth -= 1,
            b':' if depth == 1 => fields += 1,
            _ => {}
        }
    }
    fields
}

impl Answer {
    pub fn read(output: &[u8]) -> Result<Answer, String> {
        let value: Value = serde_json::from_slice(output)
            .map_err(|e| format!("its answer is not valid JSON: {e}"))?;
        let fields = value.as_object().ok_or("its answer is not a JSON object")?;
        if fields_written(output) != fields.len() {
            return Err("its answer has a field twice".to_string());
        }
        check_version(fields)?;
        if let Some(name) = fields.keys().find(|k| !FIELDS.contains(&k.as_str())) {
            return Err(format!("its answer has an unknown field, `{name}`"));
        }
        let verdict = verdict(fields)?;
        let summary = fields
            .get("summary")
            .and_then(line)
            .ok_or("`summary` must be one line of text")?;
        let details = match fields.get("details") {
            None => Some(Vec::new()),
            Some(details) => details
                .as_array()
                .and_then(|all| all.iter().map(line).collect()),
        };
        Ok(Answer {
            verdict,
            summary,
            details: details.ok_or("`details` must be a list, each item one line of text")?,
        })
    }
}
