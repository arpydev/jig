use crate::repo::{helper, node};
use std::path::{Path, PathBuf};
use std::process::Command;

pub fn problem(runs: &Path, run: &str, id: Option<&str>) -> Result<Option<String>, String> {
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
    Ok(differences(&plan, &proof)?.map(|lines| {
        format!("the proof diagram doesn't match the plan diagram:\n  {lines}\nThen {fix}.")
    }))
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
