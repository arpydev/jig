mod report;

use crate::cli::{Command, Failure, Outcome};
use crate::guard::typed;
use crate::repo::Settings;
use crate::runs::{calling_session, ticket as read_ticket, Locked};
use regex::Regex;
use report::Finding;
use report::Report;
use serde_json::{json, Value};
use std::fmt::Write as _;
use std::fs;
use std::io::ErrorKind;
use std::path::Path;
use std::sync::LazyLock;
use std::time::SystemTime;

pub const COMMAND: Command = Command {
    name: "triage",
    args: "<ticket>",
    about: "Checks that every finding of a ticket run's saved review is triaged, lists the left ones that break a criterion in its pull request body, and takes in the developer's typed words for a missing review.",
    run,
};

const AGAIN: &str = "ask that reviewer to write its report again";
const NO_REVIEW: &str = "no-review";
const UNSAVED: &str = "no saved review";

static LISTED: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^- Leaves \**[SC]\d+\**\s*\[(?i:criteri(?:on|a)) ").unwrap());

pub fn answers(name: &str) -> bool {
    name == NO_REVIEW
}

struct Problem {
    says: String,
    lifted_by: Option<String>,
}

impl Problem {
    fn plain(says: String) -> Problem {
        Problem {
            says,
            lifted_by: None,
        }
    }

    fn unless_typed(says: &str, review: String) -> Problem {
        Problem {
            says: format!("{says}, or the developer types `override {NO_REVIEW} <reason>`"),
            lifted_by: Some(review),
        }
    }
}

fn given(review: &str, left: &Value) -> bool {
    left[NO_REVIEW]["line"] == review
}

fn saved(path: &Path) -> Result<Option<String>, String> {
    match fs::read_to_string(path) {
        Ok(text) => Ok(Some(text)),
        Err(e) if e.kind() == ErrorKind::NotFound => Ok(None),
        Err(e) => Err(format!("can't read {}: {e}", path.display())),
    }
}

fn bare(cell: &str) -> &str {
    cell.trim().trim_matches(['*', '`'])
}

struct Row<'a> {
    outcome: &'a str,
    why: &'a str,
}

fn rows_of<'a>(triage: &'a str, id: &str) -> Vec<Row<'a>> {
    let rows = triage.lines().filter_map(|line| {
        let mut cells = line.trim().strip_prefix('|')?.splitn(3, '|');
        let named = bare(cells.next()?).eq_ignore_ascii_case(id);
        let outcome = bare(cells.next().unwrap_or_default());
        let why = cells.next().unwrap_or_default().trim();
        let why = why.strip_suffix('|').unwrap_or(why).trim_end();
        named.then_some(Row { outcome, why })
    });
    rows.collect()
}

fn leaves(finding: &Finding, why: &str) -> String {
    let first = finding.text.lines().next().unwrap_or_default();
    let unmarked = first
        .strip_prefix("- ")
        .or_else(|| first.strip_prefix("* "));
    let first = unmarked.unwrap_or(first);
    format!("- Leaves {first} Reason: {why}")
}

#[derive(Default)]
struct Checked {
    problems: Vec<Problem>,
    lines: Vec<String>,
}

impl Checked {
    fn check_rows(&mut self, finding: &Finding, triage: &str, file: &str) {
        let id = &finding.id;
        let rows = rows_of(triage, id);
        let says = match rows.len() {
            0 => Some(format!("{id} has no row in {file}")),
            1 => None,
            count => Some(format!("{id} has {count} rows in {file}")),
        };
        self.problems.extend(says.map(Problem::plain));
        let is = |row: &Row, outcome: &str| row.outcome.eq_ignore_ascii_case(outcome);
        if rows.iter().any(|row| !is(row, "fixed") && !is(row, "left")) {
            let says = format!("{id}'s row says neither fixed nor left");
            self.problems.push(Problem::plain(says));
        }
        if !finding.breaks_a_criterion {
            return;
        }
        for row in rows.iter().filter(|row| !is(row, "fixed")) {
            if row.why.chars().any(char::is_alphanumeric) {
                self.lines.push(leaves(finding, row.why));
            } else {
                let says = format!("{id} is left, and it breaks an acceptance criterion: fix it, or give the reason in its row's Why column");
                self.problems.push(Problem::plain(says));
            }
        }
    }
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
    (!says.is_empty()).then(|| Problem::unless_typed(&what, whole))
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

fn check(runs: &Path, ticket: &str) -> Result<(usize, Checked), String> {
    let path = runs.join(format!("{ticket}-review.md"));
    let review = saved(&path)?;
    let text = review.as_deref().unwrap_or_default();
    let reports = [
        Report::of(text, "Spec", "S", Some("## Correctness")),
        Report::of(text, "Correctness", "C", None),
    ];
    let file = format!("{ticket}-triage.md");
    let triage = saved(&runs.join(&file))?.unwrap_or_default();
    let mut checked = Checked::default();
    checked
        .problems
        .extend(unreviewed(&path, review.as_deref(), &reports));
    for report in &reports {
        checked.problems.extend(report.broken(text));
        checked.problems.extend(report.numbering());
        for finding in &report.findings {
            checked.check_rows(finding, &triage, &file);
        }
    }
    let count = reports.iter().map(|report| report.findings.len()).sum();
    if count > 0 {
        checked.problems.extend(outdated(&path, &runs.join(&file)));
    }
    Ok((count, checked))
}

fn outstanding(problems: &[Problem], left: &Value) -> Vec<String> {
    let open = problems.iter().filter(|problem| {
        let lifted = problem.lifted_by.as_ref();
        !lifted.is_some_and(|review| given(review, left))
    });
    open.map(|problem| problem.says.clone()).collect()
}

fn listed(problems: &[String]) -> String {
    format!("triage not done:\n- {}", problems.join("\n- "))
}

fn body_file(ticket: &str) -> String {
    format!("{ticket}-pr-body.md")
}

fn in_body(runs: &Path, ticket: &str, lines: &[String]) -> Result<(), String> {
    let file = body_file(ticket);
    let body = saved(&runs.join(&file))?.unwrap_or_default();
    let has = |line: &String| body.lines().any(|own| own.trim_end() == line.as_str());
    if lines.iter().all(has) {
        return Ok(());
    }
    Err(format!(
        "{file} doesn't list every left finding that breaks a criterion. Run `~/.jig/bin/jig triage {ticket}` to add the lines."
    ))
}

pub fn require(runs: &Path, ticket: &str, state: &Value) -> Result<(), String> {
    let (_, checked) = check(runs, ticket)?;
    let open = outstanding(&checked.problems, &state["left"]);
    if open.is_empty() {
        return in_body(runs, ticket, &checked.lines);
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
    for review in problems.iter().filter_map(|p| p.lifted_by.as_ref()) {
        if given(review, &state["left"]) {
            continue;
        }
        let spent = typed(&session, NO_REVIEW, "triage-leaves-a-finding", &command)
            .map_err(|fault| format!("can't take in the typed words: {}", fault.step))?;
        if let Some(reason) = spent {
            state["left"][NO_REVIEW] = json!({"line": review, "reason": reason});
        }
    }
    Ok(())
}

fn list_left(path: &Path, lines: &[String]) -> Result<(), String> {
    let before = saved(path)?;
    let own = before.as_deref().unwrap_or_default().lines();
    let mut body: Vec<&str> = own.filter(|line| !LISTED.is_match(line)).collect();
    body.extend(lines.iter().map(String::as_str));
    let mut after = body.join("\n");
    if !after.is_empty() {
        after.push('\n');
    }
    if after == before.unwrap_or_default() {
        return Ok(());
    }
    fs::write(path, after).map_err(|e| format!("can't write {}: {e}", path.display()))
}

fn passed(ticket: &str, count: usize, checked: &Checked, state: &Value) -> String {
    let mut said = format!("{ticket}: triage passes, {count} findings.\n");
    if checked.problems.iter().any(|p| p.lifted_by.is_some()) {
        let reason = state["left"][NO_REVIEW]["reason"].as_str();
        let reason = reason.unwrap_or_default();
        let _ = writeln!(
            said,
            "Left on the developer's words: {NO_REVIEW} ({reason})"
        );
    }
    if !checked.lines.is_empty() {
        let _ = writeln!(said, "Listed in {}:", body_file(ticket));
        for line in &checked.lines {
            let _ = writeln!(said, "{line}");
        }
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
    let (count, checked) = check(&runs, ticket)?;
    let before = held.state["left"].clone();
    take_words(ticket, &mut held.state, &checked.problems)?;
    if held.state["left"] != before {
        held.save()?;
    }
    let open = outstanding(&checked.problems, &held.state["left"]);
    if !open.is_empty() {
        return Err(listed(&open).into());
    }
    list_left(&runs.join(body_file(ticket)), &checked.lines)?;
    Ok(passed(ticket, count, &checked, &held.state))
}
