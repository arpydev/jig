mod bench;
mod brief;
mod cli;
mod policy;
mod repo;
mod runs;
mod schedule;
mod status;

const COMMANDS: &[cli::Command] = &[
    status::COMMAND,
    brief::COMMAND,
    bench::NEXT_COMMAND,
    bench::PRE_TOOL_COMMAND,
];

fn main() -> std::process::ExitCode {
    cli::main(COMMANDS)
}
