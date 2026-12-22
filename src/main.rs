mod bench;
mod brief;
mod claim;
mod cli;
mod doctor;
mod init;
mod pack;
mod policy;
mod repo;
mod runs;
mod schedule;
mod status;

const COMMANDS: &[cli::Command] = &[
    status::COMMAND,
    init::COMMAND,
    doctor::COMMAND,
    pack::COMMAND,
    claim::COMMAND,
    brief::COMMAND,
    bench::NEXT_COMMAND,
    bench::PRE_TOOL_COMMAND,
];

fn main() -> std::process::ExitCode {
    cli::main(COMMANDS)
}
