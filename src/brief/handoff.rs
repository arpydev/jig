use super::sections::Document;

const MAX_BYTES: usize = 2000;
const SECTIONS: [&str; 2] = ["Decisions", "Open questions"];

pub fn problems(handoff: &str) -> Vec<String> {
    let document = Document::parse(handoff);
    let mut problems = Vec::new();
    if handoff.len() > MAX_BYTES {
        problems.push(format!(
            "{} bytes; keep it to {MAX_BYTES} bytes",
            handoff.len()
        ));
    }
    if !document.intro.is_empty() {
        problems.push("text before the first section".to_string());
    }
    let names: Vec<&str> = document.sections.iter().map(|s| s.name.as_str()).collect();
    for name in names.iter().filter(|name| !SECTIONS.contains(name)) {
        problems.push(format!(
            "a section '{name}'; it holds only decisions and open questions"
        ));
    }
    for name in SECTIONS.iter().filter(|name| !names.contains(name)) {
        problems.push(format!("no section '{name}'"));
    }
    problems
}
