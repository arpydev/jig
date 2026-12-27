use crate::cli::{Command, Failure, Outcome};
use crate::guard::typed;
use crate::repo::Settings;
use crate::runs::{calling_session, ticket as read_ticket, Locked};
use regex::Regex;
use serde_json::{json, Value};
use std::collections::BTreeSet;
use std::fmt::Write as _;
use std::fs;
use std::io::ErrorKind;
use std::path::Path;
use std::sync::LazyLock;

pub const COMMAND: Command = Command {
    name: "triage",
    args: "<ticket>",
    about: "Checks that every finding of a ticket run's saved review is triaged, and takes in the developer's typed words for one that is left.",
    run,
};

static FINDING: LazyLock<Regex> = LazyLock::new(|| {
    let pattern = r"^(?:[-*] )?\**([SC])(\d+)\**\s*\[((?i:none|criteri(?:on|a) \d+(?:(?:\s*,\s*|\s+and\s+)\d+)*))\]\**(?:\s|$)";
    Regex::new(pattern).unwrap()
});

const BLOCK: &str = "### Findings";
const VERDICTS: [&str; 3] = ["PASS", "ISSUES", "BLOCKED"];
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

struct Finding {
    id: String,
    number: u32,
    breaks_a_criterion: bool,
    text: String,
}

impl Finding {
    fn read(prefix: &str, line: &str) -> Option<Finding> {
        let found = FINDING.captures(line)?;
        if &found[1] != prefix {
            return None;
        }
        Some(Finding {
            id: format!("{prefix}{}", &found[2]),
            number: found[2].parse().ok()?,
            breaks_a_criterion: !found[3].eq_ignore_ascii_case("none"),
            text: line.trim_end().to_string(),
        })
    }
}

#[derive(Default)]
struct Report {
    name: &'static str,
    prefix: &'static str,
    findings: Vec<Finding>,
    unreadable: Vec<String>,
    unanswered: Option<String>,
}

fn block_of<'a>(part: &[&'a str]) -> Vec<&'a str> {
    let after = part.iter().skip_while(|line| line.trim_end() != BLOCK);
    let mut block: Vec<&str> = after
        .skip(1)
        .copied()
        .filter(|line| !line.trim().is_empty())
        .collect();
    let verdict = |line: &&str| VERDICTS.contains(&line.trim());
    if block.last().is_some_and(verdict) {
        block.pop();
    }
    block
}

fn says_nothing(block: &[&str]) -> bool {
    let [line] = block else {
        return false;
    };
    let said = line.trim_start_matches(['-', '*', ' ']);
    let said = said.trim_end_matches(['.', '*', ' ']);
    said.eq_ignore_ascii_case("no findings")
}

impl Report {
    fn of(review: &str, name: &'static str, prefix: &'static str, until: Option<&str>) -> Report {
        let mut report = Report {
            name,
            prefix,
            ..Report::default()
        };
        let heading = format!("## {name}");
        let mut after = review.lines().skip_while(|line| line.trim_end() != heading);
        if after.next().is_none() {
            report.unanswered = Some(format!("the saved review has no `## {name}` heading"));
            return report;
        }
        let part: Vec<&str> = after
            .take_while(|line| until.is_none_or(|end| line.trim_end() != end))
            .collect();
        let block = block_of(&part);
        if !says_nothing(&block) {
            report.read(&block);
        }
        if block.is_empty() {
            report.unanswered = Some(format!(
                "the {name} report has neither numbered findings nor \"No findings\" under `{BLOCK}`"
            ));
        }
        report
    }

    fn read(&mut self, block: &[&str]) {
        for line in block {
            let detail = line.starts_with([' ', '\t']) && !FINDING.is_match(line.trim_start());
            match (Finding::read(self.prefix, line), self.findings.last_mut()) {
                (Some(finding), _) => self.findings.push(finding),
                (None, Some(last)) if detail => {
                    last.text = format!("{}\n{}", last.text, line.trim_end());
                }
                (None, _) => self.unreadable.push(line.trim().to_string()),
            }
        }
    }

    fn broken(&self, review: &str) -> Vec<Problem> {
        let name = self.name;
        let mut problems = Vec::new();
        let heading = format!("## {name}");
        let headings = review.lines().filter(|line| line.trim_end() == heading);
        let count = headings.count();
        if count > 1 {
            problems.push(Problem::plain(format!(
                "the saved review has {count} `{heading}` headings: a second review replaces the first"
            )));
        }
        if !self.unreadable.is_empty() {
            let lines = self.unreadable.join(" / ");
            problems.push(Problem::plain(format!(
                "the {name} report's findings list has a line that can't be read: {lines}: {AGAIN}"
            )));
        }
        problems
    }

    fn numbering(&self) -> Vec<Problem> {
        let mut problems = Vec::new();
        let mut seen = BTreeSet::new();
        for finding in &self.findings {
            if !seen.insert(finding.number) {
                let says = format!("two findings are numbered {}", finding.id);
                problems.push(Problem::plain(says));
            }
        }
        let last = seen.iter().next_back().copied().unwrap_or(0);
        if let Some(missing) = (1..last).find(|number| !seen.contains(number)) {
            let says = format!(
                "the {} report has no {}{missing}: findings are numbered from 1 without gaps: {AGAIN}",
                self.name, self.prefix
            );
            problems.push(Problem::plain(says));
        }
        problems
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

fn passed(ticket: &str, count: usize, state: &Value) -> String {
    let mut said = format!("{ticket}: triage passes, {count} findings.\n");
    let left = state["left"].as_object().into_iter().flatten();
    for (key, words) in left {
        let reason = words["reason"].as_str().unwrap_or_default();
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
        return Ok(passed(ticket, count, &held.state));
    }
    Err(listed(&open).into())
}
