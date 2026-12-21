mod pre_tool;
mod repo;
mod schedule;
mod status;

use std::io::Read;
use std::path::PathBuf;
use std::process::ExitCode;

fn read_spec(spec: &str, settings: &repo::Settings) -> Result<serde_json::Value, String> {
    let path = settings.runs()?.join(format!("{spec}-state.json"));
    let text = std::fs::read_to_string(&path).map_err(|_| format!("no run {spec}"))?;
    serde_json::from_str(&text).map_err(|e| format!("{} is not valid JSON: {e}", path.display()))
}

fn run(args: &[String]) -> Result<String, String> {
    let cwd = std::env::current_dir().map_err(|e| e.to_string())?;
    match args.first().map(String::as_str) {
        Some("bench-status") => {
            let spec = args.get(1).ok_or("usage: jig bench-status <spec>")?;
            let settings = repo::Settings::load(&cwd)?;
            let state = read_spec(spec, &settings)?;
            let level = status::level(&settings.run_data()?.join("grades.md"))?;
            Ok(status::status_output(
                spec,
                &state,
                level,
                &settings.runs()?,
            ))
        }
        Some("bench-next") => {
            let spec = args.get(1).ok_or("usage: jig bench-next <spec>")?;
            let settings = repo::Settings::load(&cwd)?;
            let state = read_spec(spec, &settings)?;
            Ok(schedule::next_output(spec, &state, settings.implementers()))
        }
        Some("bench-pre-tool") => {
            let mut input = String::new();
            std::io::stdin()
                .read_to_string(&mut input)
                .map_err(|e| e.to_string())?;
            let event = serde_json::from_str(&input).map_err(|e| e.to_string())?;
            Ok(pre_tool::decision(&event, &PathBuf::from(&cwd)))
        }
        _ => Err("usage: jig bench-status <spec> | bench-next <spec> | bench-pre-tool".to_string()),
    }
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match run(&args) {
        Ok(text) => {
            print!("{text}");
            ExitCode::SUCCESS
        }
        Err(message) => {
            eprintln!("{message}");
            ExitCode::FAILURE
        }
    }
}
