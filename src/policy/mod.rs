mod alone;
mod comment;
mod docs;
mod free;
pub mod git;
mod inline;
mod outbound;
mod page;
mod run;
mod said;
mod shell;
mod stage;
mod zsh;

pub use alone::asked_about;
pub use comment::{added, denial as comment_denial, may_add};
pub use docs::{doc_kind, docs_denial};
pub use free::{free_denial, named_holder_denial};
pub use inline::inline_denial;
pub use outbound::{built_in, failures, overridden, publishes, question};
pub use page::page_denial;
pub use run::{change_denial, commit_denial, grill_denial, joined, message_denial, Place};
pub use said::{adhoc, lifting, overrides, Lifting};
pub use shell::segments;
pub use stage::lists;
pub use stage::{is_the_launch, opens_pr, push_denial, stage_denial, stage_over, taken_denial};
use std::path::PathBuf;
pub use zsh::zsh_denial;

#[derive(Debug, PartialEq)]
pub struct Denial {
    pub rule: Option<&'static str>,
    pub reason: String,
}

pub struct Step {
    pub readings: Vec<(String, PathBuf)>,
}

#[derive(Default, PartialEq)]
pub enum Shell {
    #[default]
    None,
    Command,
    Unread,
}

pub struct Connector {
    pub action: String,
    pub input: serde_json::Value,
}

pub enum Edit {
    Unread,
    Text { new: String, old: Option<String> },
}

#[derive(Default)]
pub struct Call {
    pub connector: Option<Connector>,
    pub edit: Option<Edit>,
    pub folder: PathBuf,
    pub opens: Option<PathBuf>,
    pub changes: Option<PathBuf>,
    pub writes_text: Option<PathBuf>,
    pub shell: Shell,
    pub command: String,
    pub runs: String,
    pub steps: Vec<Step>,
    pub commits_in: Vec<PathBuf>,
    pub grill: Option<String>,
    pub messages_session: bool,
    pub brief: Option<String>,
    pub words: Option<Vec<String>>,
    pub sent: Vec<String>,
    pub offers_session: bool,
    pub run_watches: bool,
}
