use super::Denial;
use regex::Regex;
use std::sync::LazyLock;

const GIT: &str = r"^git(?:\s+(?:-C|-c)\s+\S+|\s+--[\w-]+(?:=\S+)?)*\s+";

fn after_git(rest: &str) -> Regex {
    Regex::new(&format!("{GIT}{rest}")).unwrap()
}

static PUSH: LazyLock<Regex> = LazyLock::new(|| after_git(r"push\b(.*)$"));
static MERGE: LazyLock<Regex> = LazyLock::new(|| after_git(r"merge(\s.*)$"));
static PULL: LazyLock<Regex> = LazyLock::new(|| after_git(r"pull\b(.*)$"));
static NEW_BRANCH: LazyLock<Regex> =
    LazyLock::new(|| after_git(r"(?:switch\s+(?:.*\s)?-[cC]\b|checkout\s+(?:.*\s)?-[bB]\b)"));
static SWITCH: LazyLock<Regex> = LazyLock::new(|| after_git(r"switch\s+([^-\s]\S*)\s*$"));
static COMMIT: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^git\s+(-C\s+\S+\s+)?commit\b").unwrap());
static FORCE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(^|\s)(--force($|[^-\w])|-f\b|-\w*f\w*\b)|\s\+\S").unwrap());
static NOTHING_NEW: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"\s(--delete|-d|--dry-run|-n)\b|\s:\S").unwrap());
static MERGE_ENDS: LazyLock<Regex> =
    LazyLock::new(|| Regex::new("--(abort|continue|quit)").unwrap());
static OF_MAIN: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^.*\s(origin/)?(main|master)\b").unwrap());
static UPDATE_BRANCH: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^gh\s+pr\s+update-branch\b").unwrap());
static LINEAR: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"--rebase\b|-r\b|--ff-only\b").unwrap());
static FOLDER: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"-C\s+(\S+)").unwrap());
static BRANCH_VERB: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"\s(?:switch|checkout)\s").unwrap());

pub enum Moves<'a> {
    New,
    To(&'a str),
}

pub fn commits(command: &str) -> bool {
    COMMIT.is_match(command)
}

pub fn is_push(command: &str) -> bool {
    PUSH.is_match(command)
}

pub fn force_push_denial(command: &str) -> Option<Denial> {
    let args = PUSH.captures(command)?.get(1)?.as_str();
    let forced = FORCE.is_match(args) && !args.contains("--force-with-lease");
    forced.then(|| Denial {
        rule: Some("force-push"),
        reason: "Use --force-with-lease, never a plain force push.".to_string(),
    })
}

pub fn pushes_nothing_new(command: &str) -> bool {
    NOTHING_NEW.is_match(command)
}

fn named(part: &str) -> Vec<&str> {
    FOLDER
        .captures_iter(part)
        .filter_map(|found| found.get(1))
        .map(|folder| folder.as_str().trim_matches(['\'', '"']))
        .collect()
}

pub fn push_folders(command: &str) -> Vec<&str> {
    named(command.split(" push").next().unwrap_or_default())
}

pub fn branch_folders(command: &str) -> Vec<&str> {
    named(BRANCH_VERB.split(command).next().unwrap_or_default())
}

pub fn moves_to(command: &str) -> Option<Moves<'_>> {
    if NEW_BRANCH.is_match(command) {
        return Some(Moves::New);
    }
    let branch = SWITCH.captures(command)?.get(1)?;
    Some(Moves::To(branch.as_str()))
}

pub fn merge_question(command: &str) -> Option<&'static str> {
    if UPDATE_BRANCH.is_match(command) {
        return Some("gh pr update-branch pushes to the author's branch and dismisses approvals. Approve only if the developer asked for it; otherwise flag it to the author.");
    }
    let rest = MERGE.captures(command)?.get(1)?.as_str();
    (!MERGE_ENDS.is_match(rest) && OF_MAIN.is_match(rest)).then_some(
        "Rebase onto origin/main is the default. Approve a merge only if a rebase isn't practical.",
    )
}

pub fn pull_question(command: &str) -> Option<&'static str> {
    let args = PULL.captures(command)?.get(1)?.as_str();
    (!LINEAR.is_match(args)).then_some(
        "git pull without --rebase or --ff-only can create a merge commit. Approve, or use --rebase.",
    )
}
