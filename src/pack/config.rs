use crate::repo::{claude_home, Settings};
use serde_json::{Map, Value};
use std::fs;
use std::io::ErrorKind;
use std::path::{Path, PathBuf};
use std::time::Duration;

const DEFAULT_TIMEOUT: u64 = 60;
const LONGEST_TIMEOUT: u64 = 3600;

#[derive(Debug, PartialEq)]
pub struct Check {
    pub command: Vec<String>,
    pub timeout: Duration,
}

fn installed() -> Vec<PathBuf> {
    fs::read_to_string(claude_home().join("workflow-packs"))
        .unwrap_or_default()
        .lines()
        .map(PathBuf::from)
        .filter(|pack| pack.is_absolute())
        .collect()
}

fn checks_in(pack_json: &Path) -> Result<Map<String, Value>, String> {
    let named = |problem: &str| format!("{}: {problem}", pack_json.display());
    let text = match fs::read_to_string(pack_json) {
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(Map::new()),
        other => other.map_err(|e| named(&e.to_string()))?,
    };
    let values: Value =
        serde_json::from_str(&text).map_err(|e| named(&format!("not valid JSON: {e}")))?;
    let fields = values
        .as_object()
        .ok_or_else(|| named("not a JSON object"))?;
    match fields.get("checks") {
        None => Ok(Map::new()),
        Some(checks) => checks
            .as_object()
            .cloned()
            .ok_or_else(|| named("`checks` must be an object of named checks")),
    }
}

fn command(value: Option<&Value>, pack: &Path) -> Result<Vec<String>, String> {
    let words: Option<Vec<&str>> = value
        .and_then(Value::as_array)
        .and_then(|all| all.iter().map(Value::as_str).collect());
    let words = words
        .filter(|w| w.first().is_some_and(|program| !program.is_empty()))
        .ok_or("command must be a list of text, starting with the program")?;
    let folder = pack.to_string_lossy();
    let words: Vec<String> = words
        .into_iter()
        .map(|w| w.replace("{pack}", &folder))
        .collect();
    if words[0].contains('/') && !Path::new(&words[0]).is_absolute() {
        return Err(format!(
            "command starts with {}, which would run from the project; write {{pack}}/ before it",
            words[0]
        ));
    }
    Ok(words)
}

fn timeout(value: Option<&Value>) -> Result<Duration, String> {
    let seconds = match value {
        None => Some(DEFAULT_TIMEOUT),
        Some(value) => value.as_u64(),
    };
    seconds
        .filter(|s| (1..=LONGEST_TIMEOUT).contains(s))
        .map(Duration::from_secs)
        .ok_or_else(|| format!("timeoutSeconds must be a whole number from 1 to {LONGEST_TIMEOUT}"))
}

fn parse(definition: &Value, pack: &Path) -> Result<Check, String> {
    let fields = definition.as_object().ok_or("not an object")?;
    if let Some(name) = fields
        .keys()
        .find(|k| !["command", "timeoutSeconds"].contains(&k.as_str()))
    {
        return Err(format!("unknown field `{name}`"));
    }
    Ok(Check {
        command: command(fields.get("command"), pack)?,
        timeout: timeout(fields.get("timeoutSeconds"))?,
    })
}

fn listed(settings: &Settings, name: &str) -> bool {
    settings
        .values
        .get("packChecks")
        .and_then(Value::as_array)
        .is_some_and(|names| names.iter().any(|n| n == name))
}

pub fn find(cwd: &Path, name: &str) -> Result<Check, String> {
    if !listed(&Settings::load(cwd)?, name) {
        return Err("this project's settings don't list it in packChecks".to_string());
    }
    let mut found = Vec::new();
    for pack in installed() {
        let pack_json = pack.join("pack.json");
        if let Some(definition) = checks_in(&pack_json)?.remove(name) {
            found.push((pack, pack_json, definition));
        }
    }
    match found.as_slice() {
        [] => Err("no installed pack has it".to_string()),
        [(pack, pack_json, definition)] => {
            parse(definition, pack).map_err(|e| format!("{}: {e}", pack_json.display()))
        }
        [(first, ..), (second, ..), ..] => Err(format!(
            "two packs have it: {} and {}",
            first.display(),
            second.display()
        )),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn a_check_gets_60_seconds_unless_its_pack_sets_a_timeout() {
        let seconds = |definition| {
            parse(&definition, Path::new("/pack"))
                .unwrap()
                .timeout
                .as_secs()
        };
        assert_eq!(seconds(json!({"command": ["a"]})), 60);
        assert_eq!(
            seconds(json!({"command": ["a"], "timeoutSeconds": 3600})),
            3600
        );
    }
}
