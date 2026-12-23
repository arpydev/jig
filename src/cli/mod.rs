use std::fmt::Write as _;
use std::io::Write as _;
use std::path::Path;
use std::process::ExitCode;

const HIDDEN: &str = "bench-";
const SKILLS_MAY_NEED: u32 = 3;
const VERSION: &str = match option_env!("JIG_VERSION") {
    Some(version) => version,
    None => "built from source",
};

pub enum Failure {
    Usage,
    Stopped(u8, String),
    Answered {
        code: u8,
        out: String,
        message: String,
    },
}

#[derive(Debug, PartialEq)]
struct Stop {
    code: u8,
    out: String,
    message: String,
}

impl Stop {
    fn new(code: u8, message: String) -> Stop {
        Stop {
            code,
            out: String::new(),
            message,
        }
    }
}

impl From<String> for Failure {
    fn from(message: String) -> Self {
        Failure::Stopped(1, message)
    }
}

pub type Outcome = Result<String, Failure>;

pub struct Command {
    pub name: &'static str,
    pub args: &'static str,
    pub about: &'static str,
    pub run: fn(cwd: &Path, args: &[String]) -> Outcome,
}

impl Command {
    fn usage(&self) -> String {
        format!("jig {} {}", self.name, self.args)
            .trim_end()
            .to_string()
    }
}

fn help(commands: &[Command]) -> String {
    let mut out = "usage: jig <command>\n\n".to_string();
    for command in commands.iter().filter(|c| !c.name.starts_with(HIDDEN)) {
        let _ = writeln!(out, "  {}\n      {}", command.usage(), command.about);
    }
    out
}

fn asks_for_help(arg: Option<&String>) -> bool {
    arg.is_some_and(|a| a == "--help" || a == "-h")
}

fn meets(needs: &str) -> bool {
    needs
        .parse()
        .is_ok_and(|number: u32| number <= SKILLS_MAY_NEED)
}

pub fn say(text: &str) -> Result<(), String> {
    let mut out = std::io::stdout();
    out.write_all(text.as_bytes())
        .and_then(|()| out.flush())
        .map_err(|e| format!("can't print the result: {e}"))
}

fn dispatch(commands: &[Command], cwd: &Path, args: &[String]) -> Result<String, Stop> {
    if let [flag, needs, rest @ ..] = args {
        if flag == "--needs" && meets(needs) {
            return dispatch(commands, cwd, rest);
        }
    }
    if asks_for_help(args.first()) {
        return Ok(help(commands));
    }
    if args.first().is_some_and(|a| a == "--version") {
        return Ok(format!("jig {VERSION}\n"));
    }
    let Some(command) = args
        .first()
        .and_then(|name| commands.iter().find(|c| c.name == name))
    else {
        return Err(Stop::new(2, help(commands).trim_end().to_string()));
    };
    if asks_for_help(args.get(1)) {
        return Ok(format!("usage: {}\n{}\n", command.usage(), command.about));
    }
    (command.run)(cwd, &args[1..]).map_err(|failure| match failure {
        Failure::Usage => Stop::new(2, format!("usage: {}", command.usage())),
        Failure::Stopped(code, message) => Stop::new(code, message),
        Failure::Answered { code, out, message } => Stop { code, out, message },
    })
}

pub fn main(commands: &[Command]) -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let result = std::env::current_dir()
        .map_err(|e| Stop::new(1, format!("can't read the current folder: {e}")))
        .and_then(|cwd| dispatch(commands, &cwd, &args));
    match result {
        Ok(text) => say(&text).map_or(ExitCode::FAILURE, |()| ExitCode::SUCCESS),
        Err(stop) => {
            let _ = say(&stop.out);
            if !stop.message.is_empty() {
                eprintln!("{}", stop.message);
            }
            ExitCode::from(stop.code)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const COMMANDS: &[Command] = &[
        Command {
            name: "echo",
            args: "<word>",
            about: "Says it back.",
            run: |_, args| args.first().cloned().ok_or(Failure::Usage),
        },
        Command {
            name: "stop",
            args: "",
            about: "Stops.",
            run: |_, _| Err(Failure::Stopped(7, "too big".to_string())),
        },
        Command {
            name: "bench-x",
            args: "",
            about: "",
            run: |_, _| Err("failed".to_string().into()),
        },
    ];

    fn call(args: &[&str]) -> Result<String, (u8, String)> {
        let args: Vec<String> = args.iter().map(ToString::to_string).collect();
        dispatch(COMMANDS, Path::new("/"), &args).map_err(|stop| {
            assert_eq!(stop.out, "");
            (stop.code, stop.message)
        })
    }

    #[test]
    fn a_command_gets_the_arguments_after_its_name_and_keeps_its_own_exit_code() {
        assert_eq!(call(&["echo", "hi"]), Ok("hi".to_string()));
        assert_eq!(call(&["stop"]), Err((7, "too big".to_string())));
        assert_eq!(call(&["bench-x"]), Err((1, "failed".to_string())));
    }

    #[test]
    fn a_need_it_meets_runs_the_command_and_one_it_does_not_gets_the_help_an_older_one_gives() {
        assert_eq!(call(&["--needs", "3", "echo", "hi"]), Ok("hi".to_string()));
        for needs in ["4", "", "x"] {
            assert_eq!(call(&["--needs", needs, "echo", "hi"]), call(&["nosuch"]));
        }
    }

    #[test]
    fn wrong_usage_exits_2_with_the_commands_own_line() {
        let usage = "usage: jig echo <word>".to_string();
        assert_eq!(call(&["echo"]), Err((2, usage)));
    }

    #[test]
    fn help_lists_every_command_but_the_hidden_ones() {
        let expected = "usage: jig <command>\n\n  jig echo <word>\n      Says it back.\n  jig stop\n      Stops.\n";
        assert_eq!(call(&["--help"]), Ok(expected.to_string()));
        for args in [&[][..], &["nosuch"]] {
            assert_eq!(call(args), Err((2, expected.trim_end().to_string())));
        }
        assert_eq!(
            call(&["echo", "--help"]),
            Ok("usage: jig echo <word>\nSays it back.\n".to_string())
        );
    }
}
