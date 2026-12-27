use super::{Problem, AGAIN};
use regex::Regex;
use std::collections::BTreeSet;
use std::sync::LazyLock;

static FINDING: LazyLock<Regex> = LazyLock::new(|| {
    let pattern = r"^(?:[-*] )?\**([SC])(\d+)\**\s*\[((?i:none|criteri(?:on|a) \d+(?:(?:\s*,\s*|\s+and\s+)\d+)*))\]\**(?:\s|$)";
    Regex::new(pattern).unwrap()
});

const BLOCK: &str = "### Findings";
const VERDICTS: [&str; 3] = ["PASS", "ISSUES", "BLOCKED"];
pub struct Finding {
    pub id: String,
    number: u32,
    pub breaks_a_criterion: bool,
    pub text: String,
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
pub struct Report {
    name: &'static str,
    prefix: &'static str,
    pub findings: Vec<Finding>,
    unreadable: Vec<String>,
    pub unanswered: Option<String>,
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
    pub fn of(
        review: &str,
        name: &'static str,
        prefix: &'static str,
        until: Option<&str>,
    ) -> Report {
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

    fn numbered(&self, line: &str) -> bool {
        let bare = line.trim_start_matches([' ', '\t', '-', '*', '_', '~', '`', '>']);
        let after = bare.strip_prefix(self.prefix);
        after.is_some_and(|rest| rest.starts_with(|c: char| c.is_ascii_digit()))
    }

    fn read(&mut self, block: &[&str]) {
        for line in block {
            let detail = line.starts_with([' ', '\t'])
                && !self.numbered(line)
                && !FINDING.is_match(line.trim_start());
            match (Finding::read(self.prefix, line), self.findings.last_mut()) {
                (Some(finding), _) => self.findings.push(finding),
                (None, Some(last)) if detail => {
                    last.text = format!("{}\n{}", last.text, line.trim_end());
                }
                (None, _) => self.unreadable.push(line.trim().to_string()),
            }
        }
    }

    pub fn broken(&self, review: &str) -> Vec<Problem> {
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

    pub fn numbering(&self) -> Vec<Problem> {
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
