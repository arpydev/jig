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

const COMMANDS: &[cli::Command] = &[
    status::COMMAND,
    status::NEXT,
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
    hosts::ADVANCE,
    brief::COMMAND,
    bench::PRE_TOOL_COMMAND,
];

fn main() -> std::process::ExitCode {
    cli::main(COMMANDS)
}
