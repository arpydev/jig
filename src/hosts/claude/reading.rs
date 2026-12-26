use super::guard::{entered, unquoted, VALUE};
use crate::policy::{segments, Step};
use regex::Regex;
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

static OPTIONS: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!(
        r"^git((?:\s+-[Cc]\s+{VALUE}|\s+--[\w-]+(?:={VALUE})?)*)\s"
    ))
    .unwrap()
});
static SUBCOMMAND: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(&format!(r"\s+({VALUE})")).unwrap());
static FOLDER_OPTION: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(&format!(r"\s(-[Cc])\s+({VALUE})")).unwrap());
static CD: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(&format!(r"^cd\s+({VALUE}|\S+)$")).unwrap());

fn entered_by_cd(command: &str, folder: PathBuf) -> PathBuf {
    match CD.captures(command) {
        Some(found) => entered(&folder, &found[1]),
        None => folder,
    }
}

fn worked_in(options: &str, folder: &Path) -> PathBuf {
    let named = FOLDER_OPTION.captures_iter(options);
    let named = named.filter(|option| &option[1] == "-C");
    named.fold(folder.to_path_buf(), |folder, option| {
        entered(&folder, &option[2])
    })
}

fn plain_git(command: &str, folder: &Path) -> Option<(String, PathBuf)> {
    let options = OPTIONS.captures(command)?.get(1)?;
    let written = &command[options.end()..];
    let plain = SUBCOMMAND.replace(written, |word: &regex::Captures| {
        format!(" {}", unquoted(&word[1]))
    });
    let quoted = options.as_str().contains(['\'', '"', '\\']);
    (plain != written || quoted)
        .then(|| (format!("git{plain}"), worked_in(options.as_str(), folder)))
}

fn readings(command: &str, folder: &Path) -> Vec<(String, PathBuf)> {
    let mut out = vec![(command.to_string(), folder.to_path_buf())];
    out.extend(plain_git(command, folder));
    out
}

pub fn steps(command: &str, folder: &Path) -> Vec<Step> {
    let mut folder = folder.to_path_buf();
    let step = |segment| {
        folder = entered_by_cd(segment, std::mem::take(&mut folder));
        Step {
            readings: readings(segment, &folder),
        }
    };
    segments(command).into_iter().map(step).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_quoted_git_command_is_also_read_plain_in_the_folder_it_names() {
        let steps = steps("cd /a && git -C 'my dir' 'push' -f", Path::new("/w"));
        let (text, folder) = &steps[1].readings[1];
        assert_eq!(text, "git push -f");
        assert_eq!(folder, Path::new("/a/my dir"));
    }
}
