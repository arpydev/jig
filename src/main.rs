mod brief;
mod claim;
mod cli;
mod doctor;
mod events;
mod gate;
mod grill;
mod guard;
mod hosts;
mod init;
mod json;
mod launch;
mod pack;
mod policy;
mod repo;
mod runs;
mod schedule;
mod status;
mod transition;
mod ui;
mod workflow;

const COMMANDS: &[cli::Command] = &[
    status::COMMAND,
    status::NEXT,
    status::RUNS,
    hosts::GRILL,
    hosts::SPEC,
    hosts::TICKETS,
    hosts::IMPLEMENT,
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
    transition::ENDED,
    transition::TRIAGE,
    hosts::ADVANCE,
    hosts::FREE,
    hosts::EVENTS,
    brief::COMMAND,
    hosts::GUARD,
    ui::COMMAND,
];

fn main() -> std::process::ExitCode {
    cli::main(COMMANDS)
}
