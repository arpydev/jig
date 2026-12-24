mod bench;
mod brief;
mod claim;
mod cli;
mod doctor;
mod gate;
mod grill;
mod hosts;
mod init;
mod launch;
mod pack;
mod policy;
mod repo;
mod runs;
mod schedule;
mod status;
mod transition;
mod workflow;

const TICKET_HOSTS: transition::Hosts = transition::Hosts {
    usual: "claude",
    stops_at_review: "codex",
    why_it_stops: "Codex doesn't run the review phase or later (#68): a Codex-owned run hands over to Claude when it advances to review, and --take can't override that",
    model: |stage| if matches!(stage, "A" | "D") { "opus" } else { "sonnet" },
};

const ADVANCE: cli::Command = cli::Command {
    name: "advance",
    args: transition::ADVANCE_ARGS,
    about: transition::ADVANCE_ABOUT,
    run: |cwd, args| transition::advance(&TICKET_HOSTS, cwd, args),
};

const COMMANDS: &[cli::Command] = &[
    status::COMMAND,
    status::NEXT,
    hosts::GRILL,
    hosts::SPEC,
    hosts::TICKETS,
    hosts::IMPLEMENT_SPEC,
    hosts::REVIEW,
    hosts::RETRO,
    hosts::RESUME,
    gate::COMMAND,
    hosts::LAUNCH,
    init::COMMAND,
    hosts::DOCTOR,
    pack::COMMAND,
    claim::COMMAND,
    transition::REPORT,
    transition::CHECKS,
    transition::MERGE,
    ADVANCE,
    brief::COMMAND,
    bench::PRE_TOOL_COMMAND,
];

fn main() -> std::process::ExitCode {
    cli::main(COMMANDS)
}
