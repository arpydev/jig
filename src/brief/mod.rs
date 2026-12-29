mod handoff;
mod records;
mod sections;

use crate::cli::{Command, Failure, Outcome};
use crate::repo::Settings;
use crate::runs::{self, stage_of, Kind, PHASES};
use crate::schedule;
use records::{reference, saved_list, saved_text, Piece, Record};
use serde_json::{json, Value};
use std::fmt::Write as _;
use std::path::{Path, PathBuf};

const SCHEMA_VERSION: u32 = 1;
const MAX_BYTES: usize = 12_000;
const TOO_BIG: u8 = 3;
const STAGES: [&str; 4] = ["A", "B", "C", "D"];

pub const COMMAND: Command = Command {
    name: "brief",
    args: "<ticket> <A|B|C|D|phase> [--json] [--oversized] | <ticket> --check-handoff | <spec run>",
    about: "Builds what a stage's session, or a spec run's next one, starts from, or checks the handoff, writing nothing.",
    run: command,
};

#[derive(Clone, Copy)]
enum At {
    Stage(&'static str),
    Phase(&'static str),
}

impl At {
    fn named(word: &str) -> Option<At> {
        let known = |names: &[&'static str]| names.iter().copied().find(|name| *name == word);
        let stage = known(&STAGES).map(At::Stage);
        stage.or_else(|| known(&PHASES).map(At::Phase))
    }
}

struct Source {
    part: &'static str,
    path: PathBuf,
    section: Option<String>,
    bytes: Option<usize>,
}

impl Source {
    fn line(&self) -> String {
        let size = self
            .bytes
            .map_or_else(String::new, |b| format!("{b} bytes, "));
        let path = self.path.display();
        let place = match (&self.section, self.part) {
            (Some(section), "reference") => format!("\"{section}\" row in {path}"),
            (Some(section), _) => format!("\"{section}\" in {path}"),
            (None, "handoff") => format!("the rest of {path}"),
            (None, _) => path.to_string(),
        };
        format!("- {}: {size}{place}\n", self.part)
    }

    fn json(&self) -> Value {
        json!({"part": self.part, "path": self.path, "section": self.section, "bytes": self.bytes})
    }
}

fn first_phase(stage: &str, current: &str) -> &'static str {
    let phases = || PHASES.into_iter().filter(|p| stage_of(p) == stage);
    phases()
        .find(|p| *p == current)
        .or_else(|| phases().next())
        .unwrap_or(PHASES[0])
}

struct Brief {
    run: String,
    stage: &'static str,
    phase: &'static str,
    text: String,
    sources: Vec<Source>,
    missing: Vec<&'static str>,
    left_out: Option<Source>,
}

impl Brief {
    fn build(cwd: &Path, run: &str, from: At) -> Result<Brief, String> {
        let runs = Settings::load(cwd)?.runs()?;
        let saved = runs::ticket(&runs, run)?;
        let record = |name: &str| Record::read(runs.join(format!("{run}-{name}.md")));
        let (mut handoff, mut plan) = (record("handoff")?, record("plan")?);
        let state = runs.join(format!("{run}-implement.json"));
        let criteria = saved_text(&saved, "criteria", &state);
        let done = saved_list(&saved, "done", &state);
        let mut brief = Brief::start(run, from, &saved, state);

        let criteria = criteria.or_else(|| handoff.body("Agreed understanding"));
        brief.part("criteria", "Acceptance criteria as agreed", criteria);
        brief.plan(plan.body("Changes"), handoff.body("Plan"));
        let done = done.or_else(|| handoff.body("Done so far"));
        brief.part("done", "Done so far", done);

        let own = match brief.phase {
            "build" => vec![plan.headed("Tests"), plan.headed("Must not change")],
            "review" | "deploy" | "verify" => vec![plan.headed("Tests")],
            "retro" => vec![record("verify")?.headed("Not tested")],
            _ => vec![],
        };
        let older = handoff.headed("Read first").ok().map(Ok);
        brief.stage_sections(older.into_iter().chain(own));
        let title = format!("Reference for the {} phase", brief.phase);
        brief.part("reference", &title, Some(reference(brief.phase)?));
        brief.part("handoff", "Decisions and open questions", handoff.rest());
        Ok(brief)
    }

    fn start(run: &str, from: At, saved: &Value, path: PathBuf) -> Brief {
        let current = saved["phase"].as_str().unwrap_or_default();
        let (stage, phase) = match from {
            At::Stage(stage) => (stage, first_phase(stage, current)),
            At::Phase(phase) => (stage_of(phase), phase),
        };
        let owner = &saved["owner"];
        let place = match (owner["branch"].as_str(), owner["worktree"].as_str()) {
            (Some(branch), Some(worktree)) => format!("Branch {branch} in worktree {worktree}."),
            _ => "No branch recorded yet.".to_string(),
        };
        Brief {
            run: run.to_string(),
            stage,
            phase,
            text: format!(
                "# {run}: stage {stage}, from the {phase} phase\n\n{place} The run is at the {current} phase.\n"
            ),
            sources: vec![Source {
                part: "run",
                path,
                section: None,
                bytes: None,
            }],
            missing: Vec::new(),
            left_out: None,
        }
    }

    fn plan(&mut self, agreed: Option<Piece>, handoff: Option<Piece>) {
        if let (Some(agreed), Some(other)) = (&agreed, &handoff) {
            let lines = |piece: &Piece| -> Vec<String> {
                piece.text.lines().map(|l| l.trim_end().into()).collect()
            };
            self.left_out = (lines(agreed) != lines(other)).then(|| Source {
                part: "plan",
                path: other.path.clone(),
                section: other.section.clone(),
                bytes: Some(other.text.len()),
            });
        }
        self.part("plan", "Plan", agreed.or(handoff));
    }

    fn add(&mut self, part: &'static str, piece: Piece) {
        if let Some(heading) = &piece.heading {
            let _ = write!(self.text, "\n## {heading}\n");
        }
        let _ = write!(self.text, "\n{}\n", piece.text);
        self.sources.push(Source {
            part,
            path: piece.path,
            section: piece.section,
            bytes: Some(piece.text.len()),
        });
    }

    fn part(&mut self, part: &'static str, title: &str, piece: Option<Piece>) {
        let _ = write!(self.text, "\n# {title}\n");
        if let Some(piece) = piece {
            self.add(part, piece);
        } else {
            self.missing.push(part);
            self.text += "\nNot recorded.\n";
        }
    }

    fn stage_sections(&mut self, wanted: impl Iterator<Item = Result<Piece, &'static str>>) {
        let (found, missing): (Vec<_>, Vec<_>) = wanted.partition(Result::is_ok);
        if !found.is_empty() {
            self.text += "\n# Sections this stage needs\n";
        }
        for piece in found.into_iter().flatten() {
            self.add("sections", piece);
        }
        self.missing
            .extend(missing.into_iter().filter_map(Result::err));
    }

    fn summary(&self) -> String {
        let mut out = format!(
            "Brief for {}, stage {} ({} phase): {} of {MAX_BYTES} bytes\n\nSources:\n",
            self.run,
            self.stage,
            self.phase,
            self.text.len()
        );
        out.extend(self.sources.iter().map(Source::line));
        if !self.missing.is_empty() {
            let _ = writeln!(out, "Not recorded: {}", self.missing.join(", "));
        }
        if let Some(Source { path, section, .. }) = &self.left_out {
            let name = section.as_deref().unwrap_or("Plan");
            let path = path.display();
            let _ = writeln!(
                out,
                "Left out, as it differs from the plan file: \"{name}\" in {path}"
            );
        }
        out
    }

    fn text(&self) -> String {
        format!("{}\n---\n\n{}", self.summary(), self.text)
    }

    fn json(&self) -> Value {
        json!({
            "schemaVersion": SCHEMA_VERSION,
            "run": self.run,
            "stage": self.stage,
            "phase": self.phase,
            "bytes": self.text.len(),
            "limit": MAX_BYTES,
            "sources": self.sources.iter().map(Source::json).collect::<Vec<_>>(),
            "missing": self.missing,
            "leftOut": self.left_out.iter().map(Source::json).collect::<Vec<_>>(),
            "brief": self.text,
        })
    }

    fn fits(&self) -> Result<(), String> {
        if self.text.len() <= MAX_BYTES {
            return Ok(());
        }
        let advice = "Too big for a fresh session: shorten the largest source, or pass --oversized to print it anyway.";
        Err(format!("{}\n{advice}", self.summary()))
    }
}

fn check_handoff(cwd: &Path, run: &str) -> Outcome {
    let runs = Settings::load(cwd)?.runs()?;
    runs::ticket(&runs, run)?;
    let path = runs.join(format!("{run}-handoff.md"));
    let text = records::read(&path)?.ok_or_else(|| format!("{} is missing", path.display()))?;
    let problems = handoff::problems(&text);
    if problems.is_empty() {
        return Ok(format!("Handoff OK ({} bytes).\n", text.len()));
    }
    let list = problems.join("\n- ");
    Err(format!("{} is not ready:\n- {list}", path.display()).into())
}

pub fn handoff_problems(runs: &Path, run: &str) -> Vec<String> {
    let path = runs.join(format!("{run}-handoff.md"));
    match records::read(&path) {
        Ok(Some(text)) => handoff::problems(&text),
        Ok(None) => vec![format!("{} is missing", path.display())],
        Err(why) => vec![why],
    }
}

pub fn parts(
    cwd: &Path,
    run: &str,
    phase: &str,
    oversized: bool,
) -> Result<Vec<(&'static str, PathBuf)>, String> {
    let from = At::named(phase).ok_or_else(|| format!("no phase {phase}"))?;
    let brief = Brief::build(cwd, run, from)?;
    if !oversized {
        brief.fits()?;
    }
    let sources = brief.sources.into_iter();
    Ok(sources.map(|source| (source.part, source.path)).collect())
}

fn spec_brief(cwd: &Path, run: &str) -> Outcome {
    match runs::spec_first(&Settings::load(cwd)?.runs()?, run)? {
        (Kind::Spec, state) => Ok(format!("{}\n", schedule::brief_next(run, &state))),
        (Kind::Ticket, _) => Err(Failure::Usage),
    }
}

fn command(cwd: &Path, args: &[String]) -> Outcome {
    let (flags, words): (Vec<&str>, Vec<&str>) = args
        .iter()
        .map(String::as_str)
        .partition(|a| a.starts_with("--"));
    if let ([run], ["--check-handoff"]) = (&words[..], &flags[..]) {
        return check_handoff(cwd, run);
    }
    if let ([run], []) = (&words[..], &flags[..]) {
        return spec_brief(cwd, run);
    }
    let [run, from] = words[..] else {
        return Err(Failure::Usage);
    };
    let known = flags.iter().all(|f| ["--json", "--oversized"].contains(f));
    let Some(from) = At::named(from).filter(|_| known) else {
        return Err(Failure::Usage);
    };
    let brief = Brief::build(cwd, run, from)?;
    if !flags.contains(&"--oversized") {
        brief.fits().map_err(|why| Failure::Stopped(TOO_BIG, why))?;
    }
    Ok(if flags.contains(&"--json") {
        format!("{:#}\n", brief.json())
    } else {
        brief.text()
    })
}
