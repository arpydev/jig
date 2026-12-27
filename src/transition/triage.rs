mod report;

use crate::cli::{Command, Failure, Outcome};
use crate::guard::typed;
use crate::repo::Settings;
use crate::runs::{calling_session, ticket as read_ticket, Locked};
use report::Finding;
use report::Report;
use serde_json::{json, Value};
use std::fmt::Write as _;
use std::fs;
use std::io::ErrorKind;
use std::path::Path;
use std::time::SystemTime;

pub const COMMAND: Command = Command {
    name: "triage",
    args: "<ticket>",
    about: "Checks that every finding of a ticket run's saved review is triaged, and takes in the developer's typed words for one that is left.",
    run,
};

const AGAIN: &str = "ask that reviewer to write its report again";
const NO_REVIEW: &str = "no-review";
const UNSAVED: &str = "no saved review";

pub fn answers(name: &str) -> bool {
    name == NO_REVIEW || name.starts_with("leave-")
}

struct Words {
    key: String,
    line: String,
}

impl Words {
    fn name(&self) -> String {
        if self.key == NO_REVIEW {
            return self.key.clone();
        }
        format!("leave-{}", self.key.to_lowercase())
    }

    fn given(&self, left: &Value) -> bool {
        left[&self.key]["line"] == self.line.as_str()
    }
}

struct Problem {
    says: String,
    lifted_by: Option<Words>,
}

impl Problem {
    fn plain(says: String) -> Problem {
        Problem {
            says,
            lifted_by: None,
        }
    }

    fn needs(says: &str, key: &str, line: String) -> Problem {
        let words = Words {
            key: key.to_string(),
            line,
        };
        let name = words.name();
        Problem {
            says: format!("{says}, or the developer types `override {name} <reason>`"),
            lifted_by: Some(words),
        }
    }
}

fn saved(path: &Path) -> Result<Option<String>, String> {
    match fs::read_to_string(path) {
        Ok(text) => Ok(Some(text)),
        Err(e) if e.kind() == ErrorKind::NotFound => Ok(None),
        Err(e) => Err(format!("can't read {}: {e}", path.display())),
    }
}

fn outcomes<'a>(triage: &'a str, id: &str) -> Vec<&'a str> {
    let bare = |cell: &'a str| cell.trim().trim_matches(['*', '`']);
    let rows = triage.lines().filter_map(|line| {
        let mut cells = line.trim().strip_prefix('|')?.split('|');
        let named = bare(cells.next()?).eq_ignore_ascii_case(id);
        named.then(|| bare(cells.next().unwrap_or_default()))
    });
    rows.collect()
}

fn finding_problems(finding: &Finding, triage: &str, file: &str) -> Vec<Problem> {
    let id = &finding.id;
    let mut problems = Vec::new();
    let rows = outcomes(triage, id);
    match rows.len() {
        0 => problems.push(Problem::plain(format!("{id} has no row in {file}"))),
        1 => {}
        count => problems.push(Problem::plain(format!("{id} has {count} rows in {file}"))),
    }
    let is = |row: &str, outcome: &str| row.eq_ignore_ascii_case(outcome);
    if rows.iter().any(|row| !is(row, "fixed") && !is(row, "left")) {
        let says = format!("{id}'s row says neither fixed nor left");
        problems.push(Problem::plain(says));
    }
    let left = rows.iter().any(|row| !is(row, "fixed"));
    if left && finding.breaks_a_criterion {
        let says = format!("{id} is left, and it breaks an acceptance criterion: fix it");
        problems.push(Problem::needs(&says, id, finding.text.clone()));
    }
    problems
}

fn unreviewed(path: &Path, review: Option<&str>, reports: &[Report]) -> Option<Problem> {
    let says = if review.is_none() {
        format!("no saved review at {}", path.display())
    } else {
        let faults: Vec<&str> = reports
            .iter()
            .filter_map(|report| report.unanswered.as_deref())
            .collect();
        faults.join("; ")
    };
    let what = format!("{says}: save a review that reads");
    let whole = review.unwrap_or(UNSAVED).to_string();
    (!says.is_empty()).then(|| Problem::needs(&what, NO_REVIEW, whole))
}

fn changed(path: &Path) -> Option<SystemTime> {
    fs::metadata(path).and_then(|file| file.modified()).ok()
}

fn outdated(review: &Path, triage: &Path) -> Option<Problem> {
    let (reviewed, triaged) = (changed(review)?, changed(triage)?);
    let file = triage.file_name()?.to_string_lossy();
    let says =
        format!("{file} is older than the review: triage this review's findings and save it again");
    (triaged < reviewed).then(|| Problem::plain(says))
}

pub fn retire(runs: &Path, ticket: &str) -> Result<(), String> {
    let names = ["review", "triage"];
    let aside = |name: &str, nth: u32| {
        let nth = if nth > 1 {
            format!("-{nth}")
        } else {
            String::new()
        };
        runs.join(format!("{ticket}-{name}-before-reopen{nth}.md"))
    };
    let mut unused = 1;
    while names.iter().any(|name| aside(name, unused).exists()) {
        unused += 1;
    }
    for name in names {
        let from = runs.join(format!("{ticket}-{name}.md"));
        match fs::rename(&from, aside(name, unused)) {
            Err(e) if e.kind() != ErrorKind::NotFound => {
                return Err(format!("can't set {} aside: {e}", from.display()));
            }
            _ => {}
        }
    }
    Ok(())
}

fn check(runs: &Path, ticket: &str) -> Result<(usize, Vec<Problem>), String> {
    let path = runs.join(format!("{ticket}-review.md"));
    let review = saved(&path)?;
    let text = review.as_deref().unwrap_or_default();
    let reports = [
        Report::of(text, "Spec", "S", Some("## Correctness")),
        Report::of(text, "Correctness", "C", None),
    ];
    let file = format!("{ticket}-triage.md");
    let triage = saved(&runs.join(&file))?.unwrap_or_default();
    let mut problems: Vec<Problem> = unreviewed(&path, review.as_deref(), &reports)
        .into_iter()
        .collect();
    for report in &reports {
        problems.extend(report.broken(text));
        problems.extend(report.numbering());
        for finding in &report.findings {
            problems.extend(finding_problems(finding, &triage, &file));
        }
    }
    let count = reports.iter().map(|report| report.findings.len()).sum();
    if count > 0 {
        problems.extend(outdated(&path, &runs.join(&file)));
    }
    Ok((count, problems))
}

fn outstanding(problems: &[Problem], left: &Value) -> Vec<String> {
    let open = problems.iter().filter(|problem| {
        let lifted = problem.lifted_by.as_ref();
        !lifted.is_some_and(|words| words.given(left))
    });
    open.map(|problem| problem.says.clone()).collect()
}

fn listed(problems: &[String]) -> String {
    format!("triage not done:\n- {}", problems.join("\n- "))
}

pub fn require(runs: &Path, ticket: &str, state: &Value) -> Result<(), String> {
    let (_, problems) = check(runs, ticket)?;
    let open = outstanding(&problems, &state["left"]);
    if open.is_empty() {
        return Ok(());
    }
    Err(format!(
        "{}\nRun `~/.jig/bin/jig triage {ticket}` once it is put right.",
        listed(&open)
    ))
}

fn take_words(ticket: &str, state: &mut Value, problems: &[Problem]) -> Result<(), String> {
    let Some(session) = calling_session()? else {
        return Ok(());
    };
    let command = format!("jig triage {ticket}");
    for words in problems.iter().filter_map(|p| p.lifted_by.as_ref()) {
        if words.given(&state["left"]) {
            continue;
        }
        let spent = typed(&session, &words.name(), "triage-leaves-a-finding", &command)
            .map_err(|fault| format!("can't take in the typed words: {}", fault.step))?;
        if let Some(reason) = spent {
            state["left"][&words.key] = json!({"line": words.line, "reason": reason});
        }
    }
    Ok(())
}

fn passed(ticket: &str, count: usize, problems: &[Problem], state: &Value) -> String {
    let mut said = format!("{ticket}: triage passes, {count} findings.\n");
    for words in problems.iter().filter_map(|p| p.lifted_by.as_ref()) {
        let key = &words.key;
        let reason = state["left"][key]["reason"].as_str().unwrap_or_default();
        let _ = writeln!(said, "Left on the developer's words: {key} ({reason})");
    }
    said
}

fn run(cwd: &Path, args: &[String]) -> Outcome {
    let [ticket] = args else {
        return Err(Failure::Usage);
    };
    let runs = Settings::load(cwd)?.runs()?;
    read_ticket(&runs, ticket)?;
    let mut held = Locked::ticket(&runs, ticket)?;
    let (count, problems) = check(&runs, ticket)?;
    let before = held.state["left"].clone();
    take_words(ticket, &mut held.state, &problems)?;
    if held.state["left"] != before {
        held.save()?;
    }
    let open = outstanding(&problems, &held.state["left"]);
    if open.is_empty() {
        return Ok(passed(ticket, count, &problems, &held.state));
    }
    Err(listed(&open).into())
}
