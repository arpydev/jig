mod alone;
mod run;
mod said;
mod stage;

pub use alone::asked_about;
pub use run::{change_denial, commit_denial, grill_denial, joined, message_denial, Place};
pub use said::{adhoc, overrides};
pub use stage::{push_denial, runs_in_background, stage_denial, stage_over, taken_denial};
use std::path::PathBuf;

#[derive(Debug, PartialEq)]
pub struct Denial {
    pub rule: Option<&'static str>,
    pub reason: String,
}

#[derive(Default)]
pub struct Call {
    pub folder: PathBuf,
    pub opens: Option<PathBuf>,
    pub changes: Option<PathBuf>,
    pub command: String,
    pub commits_in: Vec<PathBuf>,
    pub grill: Option<String>,
    pub messages_session: bool,
    pub brief: Option<String>,
    pub words: Option<Vec<String>>,
    pub offers_session: bool,
}
