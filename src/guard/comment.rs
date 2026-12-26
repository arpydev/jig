use super::{python, Fault, Request, Verdict};
use crate::policy::{self, Call, Edit};
use serde_json::json;
use std::fs;
use std::path::Path;
use std::time::Instant;

fn old_text(path: &Path) -> Result<String, Fault> {
    if !path.is_file() {
        return Ok(String::new());
    }
    fs::read_to_string(path).map_err(|_| Fault::new("IoError", "read-file"))
}

fn comment_lines(
    core: &Path,
    ext: &str,
    texts: [&str; 2],
    until: Instant,
) -> Result<[Vec<String>; 2], Fault> {
    let script = core.join("skills/setup-workflow/scripts/ratchet.py");
    let input = json!({"ext": ext, "texts": texts}).to_string();
    let mut found = None;
    python::run(&script, &["comment-lines"], input, until, |line| {
        found = serde_json::from_str::<[Vec<String>; 2]>(line).ok();
        found.is_some().then_some(true)
    })
    .map_err(|kind| Fault::new(kind, "find-comments"))?;
    found.ok_or_else(|| Fault::new("Stopped", "find-comments"))
}

pub fn verdict(request: &Request, call: &Call) -> Result<Verdict, Fault> {
    let (Some(edit), Some(path)) = (&call.edit, &call.writes_text) else {
        return Ok(Verdict::default());
    };
    let Edit::Text { new, old } = edit else {
        return Err(Fault::new("WrongShape", "read-edit"));
    };
    let Some(ext) = policy::may_add(path, new) else {
        return Ok(Verdict::default());
    };
    let old = match old {
        Some(old) => old.clone(),
        None => old_text(path)?,
    };
    let core = request.asked.core.as_deref();
    let core = core.ok_or_else(|| Fault::new("NoCore", "find-comments"))?;
    let [new, old] = comment_lines(core, &ext, [new, &old], request.until)?;
    Ok(Verdict::of(
        policy::added(&new, &old).map(policy::comment_denial),
    ))
}
