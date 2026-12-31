mod claude;
mod codex;

use crate::cli::Command;
use crate::doctor;
use crate::events;
use crate::grill;
use crate::guard;
use crate::launch::{self, Hosts};
use crate::transition;
use crate::ui;
use crate::workflow::{implement, implement_spec, resume, retro, review, spec, tickets};
use std::path::PathBuf;

const ALL: &Hosts = &[&claude::Claude, &codex::Codex];

const TICKET: &transition::HostRules = &transition::HostRules {
    usual: "claude",
    stops_at_review: "codex",
    why_it_stops: "Codex doesn't run the review phase or later (#68): a Codex-owned run hands over to Claude when it advances to review, and --take can't override that",
    model: |stage| if matches!(stage, "A" | "C" | "D") { "opus" } else { "sonnet" },
    stage_ended: |runs, ticket| events::copy(ALL, runs, ticket),
};

pub const EVENTS: Command = Command {
    name: "events",
    args: events::ARGS,
    about: events::ABOUT,
    run: |cwd, args| events::command(ALL, cwd, args),
};

pub const GRILL: Command = Command {
    name: "grill",
    args: grill::ARGS,
    about: grill::ABOUT,
    run: |cwd, args| grill::run(ALL, cwd, args),
};

pub const SPEC: Command = Command {
    name: "spec",
    args: spec::ARGS,
    about: spec::ABOUT,
    run: |cwd, args| spec::run(ALL, cwd, args),
};

pub const TICKETS: Command = Command {
    name: "tickets",
    args: tickets::ARGS,
    about: tickets::ABOUT,
    run: |cwd, args| tickets::run(ALL, cwd, args),
};

pub const IMPLEMENT_SPEC: Command = Command {
    name: "implement-spec",
    args: implement_spec::ARGS,
    about: implement_spec::ABOUT,
    run: |cwd, args| implement_spec::run(ALL, cwd, args),
};

pub const REVIEW: Command = Command {
    name: "review",
    args: review::ARGS,
    about: review::ABOUT,
    run: |cwd, args| review::run(ALL, cwd, args),
};

pub const RETRO: Command = Command {
    name: "retro",
    args: retro::ARGS,
    about: retro::ABOUT,
    run: |cwd, args| retro::run(ALL, TICKET, cwd, args),
};

pub const RESUME: Command = Command {
    name: "resume",
    args: resume::ARGS,
    about: resume::ABOUT,
    run: |cwd, args| resume::run(ALL, TICKET, cwd, args),
};

pub const IMPLEMENT: Command = Command {
    name: "implement",
    args: implement::ARGS,
    about: implement::ABOUT,
    run: |cwd, args| implement::run(ALL, TICKET, cwd, args),
};

pub const ADVANCE: Command = Command {
    name: "advance",
    args: transition::ADVANCE_ARGS,
    about: transition::ADVANCE_ABOUT,
    run: |cwd, args| implement::advance(ALL, TICKET, cwd, args),
};

pub const FREE: Command = Command {
    name: "free",
    args: transition::FREE_ARGS,
    about: transition::FREE_ABOUT,
    run: |cwd, args| transition::free(TICKET, cwd, args),
};

pub const LAUNCH: Command = Command {
    name: "launch",
    args: launch::ARGS,
    about: launch::ABOUT,
    run: |cwd, args| launch::run(ALL, cwd, args),
};

pub const UI: Command = Command {
    name: "ui",
    args: "",
    about: ui::ABOUT,
    run: |cwd, args| ui::run(ALL, TICKET, cwd, args),
};

pub const GUARD: Command = Command {
    name: "guard",
    args: guard::ARGS,
    about: guard::ABOUT,
    run: |cwd, args| guard::run(&claude::GUARDED, cwd, args),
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
