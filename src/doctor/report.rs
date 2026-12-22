use crate::cli::{Failure, Outcome};
use std::fmt::Write as _;

#[derive(Clone)]
pub enum Line {
    Ok(String),
    Note(String),
    Fail(String, String),
}

pub struct Report(pub Vec<(&'static str, Vec<Line>)>);

const INDENT: &str = "\n        ";

fn show(line: &Line) -> String {
    let (word, text) = match line {
        Line::Ok(text) => ("ok", text.clone()),
        Line::Note(text) => ("note", text.clone()),
        Line::Fail(text, fix) => ("FAIL", format!("{text}\nfix: {fix}")),
    };
    format!("  {word:<5} {}", text.replace('\n', INDENT))
}

impl Report {
    fn problems(&self) -> usize {
        self.0
            .iter()
            .flat_map(|(_, lines)| lines)
            .filter(|line| matches!(line, Line::Fail(..)))
            .count()
    }

    pub fn outcome(&self) -> Outcome {
        let mut out = String::new();
        for (title, lines) in &self.0 {
            let _ = writeln!(out, "{title}");
            for line in lines {
                let _ = writeln!(out, "{}", show(line));
            }
            out.push('\n');
        }
        match self.problems() {
            0 => Ok(out + "No problems found.\n"),
            n => Err(Failure::Stopped(
                1,
                format!("{out}{n} problem(s) found. Fix them, then run jig doctor again."),
            )),
        }
    }
}
