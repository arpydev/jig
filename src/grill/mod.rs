use crate::cli::{Failure, Outcome};
use crate::launch::{has_terminal, parse, Ask, Hosts, Launcher, Mode};
use crate::repo::Settings;
use std::fmt::Write as _;
use std::fs;
use std::path::Path;

pub const ARGS: &str = "[--host <host>] \"<idea>\" | --resume <launch>";
pub const ABOUT: &str =
    "Starts a grill in this terminal, or in the running session it is called from.";

fn brief(settings: &Settings, idea: &str) -> Result<String, String> {
    let skill = settings.skill("grilling")?;
    let mut text = format!(
        "Grill me about the idea below, in this conversation. Read {} and follow it. Where it names another skill you can't load, read that skill's SKILL.md beside it.\n",
        skill.display()
    );
    let additions = settings.step_additions("grill")?;
    if additions.is_empty() {
        text.push_str("This project adds nothing to the grill step.\n");
    } else {
        text.push_str("This project's step additions are already looked up. Read each before the first question:\n");
        for path in additions {
            let _ = writeln!(text, "- {}", path.display());
        }
    }
    let _ = write!(
        text,
        "End with the understanding we agreed. Don't create or publish a ticket: that is a separate step I ask for.\n\nThe idea, word for word, is the rest of this message:\n\n{idea}"
    );
    Ok(text)
}

pub fn run(roster: &'static Hosts, cwd: &Path, args: &[String]) -> Outcome {
    let (options, rest) = parse(args, &["host", "resume"]).ok_or(Failure::Usage)?;
    let named = options.get("host").copied();
    let settings = Settings::load(cwd)?;
    let launcher = Launcher::new(roster, &settings)?;
    if let Some(launch) = options.get("resume") {
        if named.is_some() || !rest.is_empty() {
            return Err(Failure::Usage);
        }
        return launcher.resume(launch, Mode::Interactive);
    }
    let [idea] = rest[..] else {
        return Err(Failure::Usage);
    };
    if idea.trim().is_empty() {
        return Err(Failure::Usage);
    }
    let ask = Ask {
        mode: Mode::Interactive,
        role: "grill".to_string(),
        run: None,
        worktree: fs::canonicalize(cwd).map_err(|e| format!("can't read this folder: {e}"))?,
        text: brief(&settings, idea)?,
    };
    if !has_terminal() {
        if let Some((host, session)) = launcher.current(named)? {
            return launcher.join(host, session, &ask);
        }
    }
    launcher.start(&ask, named, None)
}
