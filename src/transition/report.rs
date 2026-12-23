use super::{in_file_name, ticket, MAX_FIXES};
use crate::cli::{say, Command, Failure, Outcome};
use crate::repo::Settings;
use crate::runs::{replace, Locked};
use crate::schedule::{blocked_by_dependency, tickets};
use serde_json::{json, Value};
use std::fs;
use std::io::Write as _;
use std::path::Path;
use std::process::{self, Stdio};

const RESULTS: [&str; 3] = ["PASS", "ISSUES", "BLOCKED"];

pub const COMMAND: Command = Command {
    name: "report",
    args: "<run> <ticket> <file>",
    about:
        "Keeps a ticket's report and moves the ticket on by its last line: PASS, ISSUES or BLOCKED.",
    run,
};

struct Moved {
    status: &'static str,
    fixes: u64,
    why: Option<String>,
}

fn run(cwd: &Path, args: &[String]) -> Outcome {
    let [run, id, file] = args else {
        return Err(Failure::Usage);
    };
    report(&Settings::load(cwd)?, run, id, &cwd.join(file))?;
    Ok(String::new())
}

fn report(settings: &Settings, run: &str, id: &str, file: &Path) -> Result<(), String> {
    let mut held = Locked::open(&settings.runs()?, run)?;
    held.join()?;
    let found = ticket(&held.state, run, id)?;
    if let Some(why) = refusal(found, run, id) {
        return Err(why);
    }
    let text = read(file)?;
    let digest = digest(&settings.main, &text)?;
    let mut note = String::new();
    if already_counted(found, &digest) {
        note = format!("{id}: this report is already counted; showing its result again\n");
    } else {
        count(&mut held, id, &text, &digest)?;
    }
    say(&format!("{note}{}", outcome(&held.state, run, id)))?;
    if let Some(fields) = held.state["tickets"][id].as_object_mut() {
        fields.shift_remove("reporting");
    }
    held.save_with_agents()
}

fn refusal(ticket: &Value, run: &str, id: &str) -> Option<String> {
    if ticket["merging"].is_object() {
        return Some(format!(
            "ticket {id} is being merged, so it takes no report: finish that with `drive.py merge {run} {id}`"
        ));
    }
    match ticket["status"].as_str() {
        Some("pending") => Some(format!(
            "ticket {id} is pending: claim it before it reports"
        )),
        Some("merged") => Some(format!(
            "ticket {id} is merged, so it takes no more reports"
        )),
        _ => None,
    }
}

fn read(file: &Path) -> Result<Vec<u8>, String> {
    if !file.is_file() {
        return Err(format!("no such file: {}", file.display()));
    }
    fs::read(file).map_err(|e| format!("can't read {}: {e}", file.display()))
}

fn digest(main: &Path, text: &[u8]) -> Result<String, String> {
    let failed = |e| format!("can't run git: {e}");
    let mut git = process::Command::new("git")
        .args(["hash-object", "--stdin"])
        .current_dir(main)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .map_err(failed)?;
    if let Some(mut stdin) = git.stdin.take() {
        stdin.write_all(text).map_err(failed)?;
    }
    let output = git.wait_with_output().map_err(failed)?;
    if output.status.success() {
        return Ok(String::from_utf8_lossy(&output.stdout).trim().to_string());
    }
    Err("git couldn't fingerprint the report".to_string())
}

fn already_counted(ticket: &Value, digest: &str) -> bool {
    let saved = &ticket["reporting"];
    saved["digest"] == digest
        && saved["status"] == ticket["status"]
        && saved["fixes"] == ticket["fixes"]
}

fn count(held: &mut Locked, id: &str, text: &[u8], digest: &str) -> Result<(), String> {
    let fixes = held.state["tickets"][id]["fixes"].as_u64().unwrap_or(0);
    let fix = match fixes {
        0 => String::new(),
        n => format!("fix{n}-"),
    };
    let kept = held.file(&format!("{}-{fix}report.md", in_file_name(id)));
    replace(&kept, text).map_err(|e| format!("can't save {}: {e}", kept.display()))?;
    let moved = decide(last_line(text).as_deref(), fixes);
    let ticket = &mut held.state["tickets"][id];
    ticket["report"] = json!(kept.to_string_lossy());
    ticket["status"] = json!(moved.status);
    ticket["fixes"] = json!(moved.fixes);
    ticket["reporting"] = json!({"digest": digest, "status": moved.status, "fixes": moved.fixes});
    if let Some(why) = moved.why {
        ticket["blockedWhy"] = json!(why);
    } else if let Some(fields) = ticket.as_object_mut() {
        fields.shift_remove("blockedWhy");
    }
    held.save_with_agents()
}

fn last_line(text: &[u8]) -> Option<String> {
    let text = String::from_utf8_lossy(text);
    let last = text
        .split(['\n', '\r'])
        .rfind(|line| !line.trim().is_empty())?;
    let word = last.replace(|c: char| "`*_.".contains(c) || c.is_whitespace(), "");
    RESULTS.contains(&word.as_str()).then_some(word)
}

fn decide(result: Option<&str>, fixes: u64) -> Moved {
    let blocked = |why: &str| Moved {
        status: "blocked",
        fixes,
        why: Some(why.to_string()),
    };
    match result {
        Some("PASS") => Moved {
            status: "pass",
            fixes,
            why: None,
        },
        Some("ISSUES") if fixes < MAX_FIXES => Moved {
            status: "issues",
            fixes: fixes + 1,
            why: None,
        },
        Some("ISSUES") => blocked(&format!("still ISSUES after {MAX_FIXES} fixes")),
        Some(_) => blocked("the implementer reported BLOCKED"),
        None => blocked("the report's last line is not PASS, ISSUES or BLOCKED"),
    }
}

fn outcome(state: &Value, run: &str, id: &str) -> String {
    let ticket = &state["tickets"][id];
    let red = ticket["red"].as_array().map_or(&[][..], Vec::as_slice);
    let warning = if red.iter().any(|seen| seen["beforeCode"] == true) {
        String::new()
    } else {
        format!("warning: no red run before the code changed for {id}: the tests weren't seen failing first (`drive.py red`). The grader reads this.\n")
    };
    let next = match ticket["status"].as_str() {
        Some("pass") => format!("{id}: PASS. Next: `drive.py merge {run} {id}`\n"),
        Some("issues") => format!(
            "{id}: ISSUES. Start a fix agent in {} (fix {} of {MAX_FIXES}), record it with `started`, then report again\n",
            ticket["worktree"].as_str().unwrap_or("its worktree"),
            ticket["fixes"]
        ),
        _ => format!(
            "{id}: BLOCKED ({}). Tell the developer; carry on with the other tickets.\n{}",
            ticket["blockedWhy"].as_str().unwrap_or("no reason saved"),
            stuck_behind(state)
        ),
    };
    warning + &next
}

fn stuck_behind(state: &Value) -> String {
    let all = tickets(state);
    let stuck = blocked_by_dependency(&all);
    let ids: Vec<&str> = all
        .keys()
        .filter(|id| stuck.contains(*id))
        .map(String::as_str)
        .collect();
    if ids.is_empty() {
        return String::new();
    }
    format!("Also stuck behind it: {}\n", ids.join(", "))
}
