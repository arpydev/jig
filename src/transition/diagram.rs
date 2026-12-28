use super::git;
use crate::repo::{helper, node};
use serde_json::Value;
use std::path::{Path, PathBuf};
use std::process::Command;

pub struct Branch<'a> {
    pub folder: &'a Path,
    pub rev: &'a str,
}

pub fn problem(
    runs: &Path,
    run: &str,
    id: Option<&str>,
    branch: &Branch,
) -> Result<Option<String>, String> {
    let graphs = id.map_or(run.to_string(), |id| format!("{run}-{id}"));
    let file = |name: &str| runs.join(format!("{graphs}-{name}.json"));
    let (plan, proof) = (file("plan"), file("proof"));
    if !plan.exists() {
        return Ok(None);
    }
    let fix = format!("fix the code, or agree a new plan diagram with the developer (`drive.py diagram {run} plan`)");
    if !proof.exists() {
        return Ok(Some(format!(
            "the proof diagram doesn't match the plan diagram: there is none yet (`drive.py diagram {run} proof`). If it then differs, {fix}."
        )));
    }
    if let Some(since) = out_of_date(&proof, branch)? {
        return Ok(Some(format!(
            "the proof diagram is out of date: {since}. Prove again (`drive.py diagram {run} proof`)."
        )));
    }
    Ok(
        differences(&plan, &proof)?.map(|lines| match lines.strip_prefix("unverified: ") {
            Some(why) => format!(
                "the proof diagram is unverified: {why}\nFix that and prove again, or {fix}."
            ),
            None => {
                format!("the proof diagram doesn't match the plan diagram:\n  {lines}\nThen {fix}.")
            }
        }),
    )
}

fn out_of_date(proof: &Path, branch: &Branch) -> Result<Option<String>, String> {
    let read = std::fs::read(proof).map_err(|e| format!("can't read the proof diagram: {e}"))?;
    let proof: Value = serde_json::from_slice(&read).unwrap_or_default();
    let (Some(commit), Some(patterns)) = (proof["commit"].as_str(), proof["patterns"].as_array())
    else {
        return Ok(None);
    };
    let rev = format!("{}^{{commit}}", branch.rev);
    if git(branch.folder, &["rev-parse", "--verify", "-q", &rev]).is_err() {
        return Ok(None);
    }
    let mut args = vec!["diff", "--name-only", commit, branch.rev, "--"];
    args.extend(patterns.iter().filter_map(Value::as_str));
    let changed = git(branch.folder, &args)?;
    let files: Vec<&str> = changed.lines().collect();
    let since = commit.get(..7).unwrap_or(commit);
    Ok((!files.is_empty()).then(|| format!("{} changed since {since}", files.join(", "))))
}

pub fn to_show(runs: &Path, run: &str, id: &str) -> Option<PathBuf> {
    let file = |name: &str| runs.join(format!("{run}-{id}-{name}"));
    [file("proof.html"), file("pr.md")]
        .into_iter()
        .find(|page| page.exists())
}

fn differences(plan: &Path, proof: &Path) -> Result<Option<String>, String> {
    let output = Command::new(node())
        .arg(helper("diagram", "scripts/compare.mjs"))
        .args([plan, proof])
        .output()
        .map_err(|e| format!("the diagram scripts need Node: {e}"))?;
    let said = String::from_utf8_lossy(&output.stdout);
    let lines: Vec<&str> = said.trim().lines().collect();
    match output.status.code() {
        Some(0) => Ok(None),
        Some(1) if !lines.is_empty() => Ok(Some(lines.join("\n  "))),
        _ => {
            let why = String::from_utf8_lossy(&output.stderr);
            Err(format!("can't compare the diagrams: {}", why.trim()))
        }
    }
}
