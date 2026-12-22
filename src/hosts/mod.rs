mod claude;
mod codex;

use crate::cli::Command;
use crate::doctor;
use crate::grill;
use crate::launch::{self, Hosts};
use std::path::PathBuf;

const ALL: &Hosts = &[&claude::Claude, &codex::Codex];

pub const GRILL: Command = Command {
    name: "grill",
    args: grill::ARGS,
    about: grill::ABOUT,
    run: |cwd, args| grill::run(ALL, cwd, args),
};

pub const LAUNCH: Command = Command {
    name: "launch",
    args: launch::ARGS,
    about: launch::ABOUT,
    run: |cwd, args| launch::run(ALL, cwd, args),
};

pub const DOCTOR: Command = Command {
    name: "doctor",
    args: "",
    about: doctor::ABOUT,
    run: |cwd, args| doctor::run(claude::SKILLS, cwd, args),
};

fn home(variable: &str, folder: &str) -> PathBuf {
    let set = |name| std::env::var_os(name).filter(|value| !value.is_empty());
    set(variable).map_or_else(
        || PathBuf::from(set("HOME").unwrap_or_default()).join(folder),
        PathBuf::from,
    )
}
