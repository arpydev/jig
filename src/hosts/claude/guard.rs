use super::{reading, rows};
use crate::guard::{Fault, Host};
use crate::policy::{Call, Connector, Edit, Shell};
use crate::repo::{expand_user, realpath};
use regex::Regex;
use serde_json::{json, Map, Value};
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

const START_SESSION: &str = "mcp__ccd_session__start_session";
const SEND_TOOLS: [&str; 2] = ["SendMessage", "mcp__ccd_session_mgmt__send_message"];
const HANDOFF_TOOLS: [&str; 4] = [
    START_SESSION,
    "ToolSearch",
    "AskUserQuestion",
    "mcp__ccd_turn__wrap_up",
];
const RUN_WATCHES: [&str; 7] = [
    "Write",
    "Edit",
    "NotebookEdit",
    "Bash",
    "Skill",
    "SendMessage",
    START_SESSION,
];
const ONLY_CARRIES_TEXT: [&str; 13] = [
    "Read",
    "Write",
    "Edit",
    "NotebookEdit",
    "Grep",
    "Glob",
    "Agent",
    "Task",
    "AskUserQuestion",
    "ReportFindings",
    "SendUserFile",
    "mcp__ccd_turn__wrap_up",
    "mcp__ccd_turn__update_plan",
];
static ATLASSIAN_WRITE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"^mcp__.*atlassian.*__(createJiraIssue|editJiraIssue|addCommentToJiraIssue|addOrEditJiraIssueComment|transitionJiraIssue|createIssueLink|executeWrite|executeDestructive|createConfluenceContent|updateConfluenceContent|createConfluencePage|updateConfluencePage|createConfluenceFooterComment|createConfluenceInlineComment)$",
    )
    .unwrap()
});
const GRILLS: [&str; 2] = ["grilling", "grill-with-docs"];
pub const VALUE: &str = r#"(?:\\.|'[^']*'|"(?:\\.|[^"\\])*"|[^\s'"\\])+"#;

struct Commit {
    found: Regex,
    folder: Regex,
}

fn commit(value: &str) -> Commit {
    let found = format!(
        r"(?:^\s*|[;&|(]\s*|\bcd\s+({VALUE}|\S+)\s*&&\s*)git((?:\s+-[Cc]\s+{value})*)\s+commit\b"
    );
    Commit {
        found: Regex::new(&found).unwrap(),
        folder: Regex::new(&format!(r"\s(-[Cc])\s+({value})")).unwrap(),
    }
}

static COMMITS: LazyLock<[Commit; 2]> = LazyLock::new(|| [commit(r"\S+"), commit(VALUE)]);

fn double_quoted(rest: &mut std::str::Chars, out: &mut String) -> Option<()> {
    loop {
        match rest.next()? {
            '"' => return Some(()),
            '\\' => {
                let next = rest.next()?;
                if next != '"' && next != '\\' {
                    out.push('\\');
                }
                out.push(next);
            }
            other => out.push(other),
        }
    }
}

fn split_and_joined(value: &str) -> Option<String> {
    let mut out = String::new();
    let mut rest = value.chars();
    while let Some(next) = rest.next() {
        match next {
            '\'' => loop {
                match rest.next()? {
                    '\'' => break,
                    other => out.push(other),
                }
            },
            '"' => double_quoted(&mut rest, &mut out)?,
            '\\' => out.push(rest.next()?),
            ' ' | '\t' | '\r' | '\n' => {}
            other => out.push(other),
        }
    }
    Some(out)
}

pub fn unquoted(value: &str) -> String {
    split_and_joined(value).unwrap_or_else(|| value.trim_matches(['\'', '"']).to_string())
}

pub fn entered(folder: &Path, written: &str) -> PathBuf {
    folder.join(expand_user(&unquoted(written)))
}

fn commit_folder(commit: &Commit, command: &str, folder: &Path) -> Option<PathBuf> {
    let found = commit.found.captures(command)?;
    let start = found
        .get(1)
        .map_or_else(|| folder.to_path_buf(), |cd| entered(folder, cd.as_str()));
    let options = found.get(2).map_or("", |options| options.as_str());
    let named = commit.folder.captures_iter(options);
    let named = named.filter(|option| &option[1] == "-C");
    Some(named.fold(start, |folder, option| entered(&folder, &option[2])))
}

fn commits_in(command: &str, folder: &Path) -> Vec<PathBuf> {
    let mut folders: Vec<PathBuf> = COMMITS
        .iter()
        .filter_map(|commit| commit_folder(commit, command, folder))
        .collect();
    folders.dedup();
    folders
}

fn texts(node: &Value, out: &mut Vec<String>) {
    match node {
        Value::String(text) => out.push(text.clone()),
        Value::Array(all) => all.iter().for_each(|value| texts(value, out)),
        Value::Object(all) => all.values().for_each(|value| texts(value, out)),
        _ => {}
    }
}

fn filled(value: &Value) -> Option<&str> {
    value.as_str().filter(|text| !text.is_empty())
}

struct Tool<'a> {
    name: &'a str,
    input: Map<String, Value>,
    folder: &'a Path,
}

impl Tool<'_> {
    fn path(&self, keys: &[&str]) -> PathBuf {
        let written = keys.iter().find_map(|key| filled(self.input.get(*key)?));
        self.folder.join(expand_user(written.unwrap_or_default()))
    }

    fn opens(&self) -> Option<PathBuf> {
        ["Read", "Write", "Edit"]
            .contains(&self.name)
            .then(|| realpath(&self.path(&["file_path"])))
    }

    fn changes(&self) -> Option<PathBuf> {
        ["Write", "Edit", "NotebookEdit"]
            .contains(&self.name)
            .then(|| self.path(&["file_path", "notebook_path"]))
    }

    fn command_of(&self, tools: &[&str]) -> String {
        let command = self.input.get("command").and_then(Value::as_str);
        let command = command.filter(|_| tools.contains(&self.name));
        command.unwrap_or_default().to_string()
    }

    fn grill(&self) -> Option<String> {
        let skill = self.input.get("skill").and_then(Value::as_str)?;
        let skill = skill.rsplit(':').next()?;
        if self.name != "Skill" || !GRILLS.contains(&skill) {
            return None;
        }
        let args = self.input.get("args").filter(|args| !args.is_null());
        Some(args.map_or_else(String::new, |args| {
            args.as_str()
                .map_or_else(|| args.to_string(), ToString::to_string)
        }))
    }

    fn messages_session(&self) -> bool {
        let target = ["to", "session_id"]
            .iter()
            .find_map(|key| filled(self.input.get(*key)?));
        SEND_TOOLS.contains(&self.name) && target.is_some_and(|to| to.starts_with("local_"))
    }

    fn words(&self) -> Option<Vec<String>> {
        let carries = self.name == START_SESSION || SEND_TOOLS.contains(&self.name);
        carries.then(|| {
            let mut words = Vec::new();
            texts(&Value::Object(self.input.clone()), &mut words);
            words
        })
    }

    fn sent(&self) -> Vec<String> {
        let carries = ONLY_CARRIES_TEXT.contains(&self.name)
            || SEND_TOOLS.contains(&self.name)
            || self.name == START_SESSION;
        let mut sent = Vec::new();
        if !carries {
            texts(&Value::Object(self.input.clone()), &mut sent);
        }
        sent
    }

    fn writes_text(&self) -> Option<PathBuf> {
        ["Write", "Edit"]
            .contains(&self.name)
            .then(|| realpath(&self.path(&["file_path"])))
    }

    fn connector(&self) -> Option<Connector> {
        let action = ATLASSIAN_WRITE.captures(self.name)?[1].to_string();
        let input = Value::Object(self.input.clone());
        Some(Connector { action, input })
    }

    fn text(&self, key: &str) -> Option<String> {
        match self.input.get(key) {
            Some(Value::String(text)) => Some(text.clone()),
            Some(other) if !is_empty(other) => None,
            _ => Some(String::new()),
        }
    }

    fn edit(&self) -> Option<Edit> {
        let (new, old) = match self.name {
            "Write" => (self.text("content"), Some(None)),
            "Edit" => (self.text("new_string"), self.text("old_string").map(Some)),
            _ => return None,
        };
        let path = self.text("file_path");
        Some(match (path, new, old) {
            (Some(_), Some(new), Some(old)) => Edit::Text { new, old },
            _ => Edit::Unread,
        })
    }

    fn shell(&self) -> Shell {
        let unread = self.input.get("command").is_some_and(|c| !c.is_string());
        match self.name {
            "Bash" if unread => Shell::Unread,
            "Bash" => Shell::Command,
            _ => Shell::None,
        }
    }

    fn call(&self) -> Call {
        let command = self.command_of(&["Bash"]);
        let words = self.words();
        let brief = words.as_ref().filter(|_| self.name == START_SESSION);
        Call {
            folder: self.folder.to_path_buf(),
            connector: self.connector(),
            edit: self.edit(),
            opens: self.opens(),
            changes: self.changes(),
            writes_text: self.writes_text(),
            shell: self.shell(),
            steps: reading::steps(&command, self.folder),
            run_watches: RUN_WATCHES.contains(&self.name) || SEND_TOOLS.contains(&self.name),
            commits_in: commits_in(&command, self.folder),
            grill: self.grill(),
            messages_session: self.messages_session(),
            brief: brief.map(|words| words.join("\n")),
            offers_session: HANDOFF_TOOLS.contains(&self.name),
            runs: self.command_of(&["Bash", "Monitor"]),
            sent: self.sent(),
            command,
            words,
        }
    }
}

fn is_empty(input: &Value) -> bool {
    match input {
        Value::Null => true,
        Value::Bool(set) => !set,
        Value::Number(number) => number.as_f64() == Some(0.0),
        Value::String(text) => text.is_empty(),
        Value::Array(all) => all.is_empty(),
        Value::Object(_) => false,
    }
}

fn call(event: &Value, folder: &Path) -> Result<Call, Fault> {
    let input = match &event["tool_input"] {
        Value::Object(input) => input.clone(),
        empty if is_empty(empty) => Map::new(),
        _ => return Err(Fault::new("WrongShape", "read-call")),
    };
    let name = event["tool_name"].as_str().unwrap_or_default();
    Ok(Tool {
        name,
        input,
        folder,
    }
    .call())
}

fn answer(event: &str, decision: Option<(&str, &str)>, warning: Option<&str>) -> String {
    let mut out = Map::new();
    if let Some(warning) = warning {
        out.insert("systemMessage".into(), warning.into());
    }
    if let Some((decision, reason)) = decision {
        out.insert(
            "hookSpecificOutput".into(),
            json!({"hookEventName": event, "permissionDecision": decision, "permissionDecisionReason": reason}),
        );
    }
    if out.is_empty() {
        return String::new();
    }
    Value::Object(out).to_string()
}

pub const GUARDED: Host = Host {
    call,
    answer,
    own: rows::own,
    prompts: rows::prompts,
};

#[cfg(test)]
mod tests {
    use super::*;

    fn folders(command: &str) -> Vec<PathBuf> {
        commits_in(command, Path::new("/w"))
    }

    #[test]
    fn a_commit_is_placed_in_the_folder_git_works_in() {
        for (command, folder) in [
            ("git commit -m x", "/w"),
            ("git add . && git commit -m x", "/w"),
            ("cd /a && git commit -m x", "/a"),
            ("cd 'my dir' && git commit", "/w/my dir"),
            ("git -C /a -c k=v commit", "/a"),
            ("git -C \"/my shop\" commit", "/my shop"),
        ] {
            assert_eq!(folders(command), [PathBuf::from(folder)], "{command}");
        }
        for command in ["git status", "git log --grep commit", "echo git commit"] {
            assert!(folders(command).is_empty(), "{command}");
        }
    }

    #[test]
    fn a_word_loses_its_quotes_as_the_shell_would_take_them() {
        for (written, passed) in [
            (r#""a b""#, "a b"),
            (r"'a'\''b'", "a'b"),
            (r#""a\"b\c""#, r#"a"b\c"#),
            ("\"/open", "/open"),
        ] {
            assert_eq!(unquoted(written), passed, "{written}");
        }
    }
}
