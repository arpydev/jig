use super::shell::tokens;
use super::Denial;
use regex::Regex;
use std::sync::LazyLock;

const INTERPRETERS: [&str; 8] = [
    "python", "python3", "node", "ruby", "perl", "bun", "deno", "php",
];
const INLINE_FLAGS: [&str; 5] = ["-c", "-e", "-p", "--eval", "--print"];
const WRAPPERS: [&str; 5] = ["env", "command", "exec", "time", "nice"];
const SEPARATORS: [&str; 8] = [";", "&&", "||", "|", "&", "\n", "(", ")"];
const MAX_ONE_LINER: usize = 200;

static ASSIGNMENT: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^[A-Za-z_]\w*=").unwrap());
static VERSION: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"[\d.]+$").unwrap());

#[derive(Default)]
struct Simple {
    argv: Vec<String>,
    heredoc: bool,
    targets: Vec<String>,
}

fn simple_commands(command: &str) -> Vec<Simple> {
    let mut out = Vec::new();
    let mut current = Simple::default();
    let mut rest = tokens(command).into_iter();
    while let Some(token) = rest.next() {
        match token.as_str() {
            separator if SEPARATORS.contains(&separator) => {
                let heredoc = current.heredoc && separator == "|";
                out.push(std::mem::take(&mut current));
                current.heredoc = heredoc;
            }
            "<<" | "<<-" => {
                current.heredoc = true;
                rest.next();
            }
            ">" | ">>" | ">|" => current.targets.push(rest.next().unwrap_or_default()),
            "<" => {
                rest.next();
            }
            _ => current.argv.push(token),
        }
    }
    out.push(current);
    out
}

fn unwrapped(argv: &[String]) -> &[String] {
    let wrapper = |word: &String| WRAPPERS.contains(&word.as_str()) || ASSIGNMENT.is_match(word);
    let start = argv.iter().position(|word| !wrapper(word));
    &argv[start.unwrap_or(argv.len())..]
}

fn name_of(word: &str) -> &str {
    word.rsplit('/').next().unwrap_or_default()
}

fn inline_program(argv: &[String], heredoc: bool) -> Option<String> {
    let name = name_of(argv.first()?);
    if !INTERPRETERS.contains(&VERSION.replace(name, "").as_ref()) {
        return None;
    }
    let rest = &argv[1..];
    let flag = rest
        .windows(2)
        .find(|pair| INLINE_FLAGS.contains(&pair[0].as_str()));
    if let Some([flag, program]) = flag {
        let long = program.contains('\n') || program.chars().count() > MAX_ONE_LINER;
        return long.then(|| format!("a long `{name} {flag}` program"));
    }
    let script = rest.iter().find(|a| !a.starts_with('-') || *a == "-");
    (heredoc && script.is_none_or(|a| a == "-"))
        .then(|| format!("a heredoc program fed to `{name}`"))
}

fn file_write(command: &Simple, argv: &[String], temp: &[String]) -> Option<String> {
    let first = argv.first().filter(|_| command.heredoc)?;
    let tool = name_of(first);
    if tool != "cat" && tool != "tee" {
        return None;
    }
    let teed = argv[1..]
        .iter()
        .filter(|a| tool == "tee" && !a.starts_with('-'));
    let written = command.targets.iter().chain(teed).find(|path| {
        !path.is_empty()
            && *path != "/dev/null"
            && !temp.iter().any(|prefix| path.starts_with(prefix.as_str()))
    })?;
    Some(format!("a heredoc written to {written} with `{first}`"))
}

pub fn inline_denial(command: &str, temp_folder: &str) -> Option<Denial> {
    let temp: Vec<String> = ["/tmp/", "/private/tmp/", "$TMPDIR", temp_folder]
        .into_iter()
        .filter(|prefix| !prefix.is_empty())
        .map(str::to_string)
        .collect();
    let problem = simple_commands(command).iter().find_map(|command| {
        let argv = unwrapped(&command.argv);
        inline_program(argv, command.heredoc).or_else(|| file_write(command, argv, &temp))
    })?;
    Some(Denial {
        rule: None,
        reason: format!("Inline code denied ({problem}). Change files with the Edit or Write tool. For a read, a transform or an API call, run a committed script (a skill's or pack's scripts/; their Scripts index lists them), or write one as a file first, with a test, and run that. A one-line -c under {MAX_ONE_LINER} characters is fine."),
    })
}
