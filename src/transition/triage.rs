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
    let pattern = r"^[\s#>*_`-]*(?:\d+\.\s+)?[*_`]*([SC])(\d+)[*_`]*\s*(?:\[([^\]]*)\]|[:.)—–-]|$)";
    Regex::new(pattern).unwrap()
});

static NUMBERED: LazyLock<Regex> = LazyLock::new(|| {
    let pattern = r"^(?:[\s#>*_`|(\[-]|\d+[.)]|\[[ xX]\])*([SC])\d+\b";
    Regex::new(pattern).unwrap()
});

static CITES: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\[\s*criteri(?:on|a)\s*\d").unwrap());

const NO_REVIEW: &str = "no-review";
const UNSAVED: &str = "no saved review";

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
    criterion: Option<String>,
    line: String,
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
            criterion: found.get(3).map(|all| all.as_str().trim().to_lowercase()),
            line: line.trim().to_string(),
        })
    }

    fn breaks_a_criterion(&self) -> bool {
        let named = self.criterion.as_deref();
        named.is_some_and(|named| named.starts_with("criteri"))
    }
}

struct Report {
    name: &'static str,
    headed: bool,
    text: String,
    findings: Vec<Finding>,
    unreadable: Vec<String>,
}

impl Report {
    fn of(review: &str, name: &'static str, prefix: &str, until: Option<&str>) -> Report {
        let heading = format!("## {name}");
        let mut after = review.lines().skip_while(|line| line.trim_end() != heading);
        let headed = after.next().is_some();
        let part: Vec<&str> = after
            .take_while(|line| until.is_none_or(|end| line.trim_end() != end))
            .collect();
        let mut findings = Vec::new();
        let mut unreadable = Vec::new();
        for line in &part {
            match Finding::read(prefix, line) {
                Some(finding) => findings.push(finding),
                None if missed(prefix, line) => unreadable.push(line.trim().to_string()),
                None => {}
            }
        }
        Report {
            name,
            headed,
            text: part.join("\n"),
            findings,
            unreadable,
        }
    }

    fn fault(&self) -> Option<String> {
        let name = self.name;
        if !self.headed {
            return Some(format!("the saved review has no `## {name}` heading"));
        }
        if !self.unreadable.is_empty() {
            let lines = self.unreadable.join(" / ");
            return Some(format!(
                "the {name} report has a finding that can't be read: {lines}"
            ));
        }
        let nothing = |line: &str| {
            let said = line.trim_start_matches([' ', '-', '*', '_', '>']);
            said.to_lowercase().starts_with("no findings")
        };
        let answered = !self.findings.is_empty() || self.text.lines().any(nothing);
        let says = format!("the {name} report has neither numbered findings nor \"No findings\"");
        (!answered).then_some(says)
    }

    fn numbering(&self, prefix: &str) -> Vec<Problem> {
        let mut problems = Vec::new();
        let mut seen = BTreeSet::new();
        for finding in &self.findings {
            if !seen.insert(finding.number) {
                let says = format!("two findings are numbered {}", finding.id);
                problems.push(Problem::plain(says));
            }
        }
        let last = seen.iter().next_back().copied().unwrap_or(0);
        for missing in (1..last).filter(|number| !seen.contains(number)) {
            let says = format!(
                "the {} report has no {prefix}{missing}: findings are numbered from 1 without gaps",
                self.name
            );
            problems.push(Problem::plain(says));
        }
        problems
    }
}

fn missed(prefix: &str, line: &str) -> bool {
    let found = NUMBERED.captures(line);
    found.is_some_and(|found| &found[1] == prefix) || CITES.is_match(line)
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
    let criterion = finding.criterion.as_deref();
    if criterion != Some("none") && !finding.breaks_a_criterion() {
        let says = format!("{id} names neither a criterion nor [none]");
        problems.push(Problem::plain(says));
    }
    let rows = outcomes(triage, id);
    match rows.len() {
        0 => problems.push(Problem::plain(format!("{id} has no row in {file}"))),
        1 => {}
        count => problems.push(Problem::plain(format!("{id} has {count} rows in {file}"))),
    }
    let left = rows.iter().any(|row| !row.eq_ignore_ascii_case("fixed"));
    if left && finding.breaks_a_criterion() {
        let says = format!("{id} is left, and it breaks an acceptance criterion: fix it");
        problems.push(Problem::needs(&says, id, finding.line.clone()));
    }
    problems
}

fn unreviewed(path: &Path, review: Option<&str>, reports: &[Report]) -> Option<Problem> {
    let says = if review.is_none() {
        format!("no saved review at {}", path.display())
    } else {
        let faults: Vec<String> = reports.iter().filter_map(Report::fault).collect();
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
    for (report, prefix) in reports.iter().zip(["S", "C"]) {
        problems.extend(report.numbering(prefix));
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
