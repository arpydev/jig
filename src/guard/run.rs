use super::{log, marker, project, Fault, Request, Verdict};
use crate::json;
use crate::launch::wrote_brief;
use crate::policy::{self, Call, Denial, Place};
use crate::repo::{claude_home, expand_user, main_checkout, realpath, Settings};
use regex::Regex;
use serde_json::{json, Map, Value};
use std::collections::BTreeSet;
use std::io::ErrorKind;
use std::path::{Path, PathBuf};
use std::{env, fs};

const BAD_PATTERN: &str = "Jig: the project's tracker.keyPattern can't be compiled by jig's regex engine (it has no lookahead, lookbehind or backreferences, and limits large repeats), so ticket keys aren't found. Change the pattern in the project settings.";

fn workflow_repos(core: Option<&Path>) -> Vec<PathBuf> {
    let set = env::var_os("WORKFLOW_CORE").filter(|core| !core.is_empty());
    let core = set
        .map(PathBuf::from)
        .or_else(|| core.map(Path::to_path_buf));
    let packs = fs::read_to_string(claude_home().join("workflow-packs")).unwrap_or_default();
    let packs = packs.lines().map(str::trim).filter(|line| !line.is_empty());
    core.into_iter()
        .chain(packs.map(expand_user))
        .filter_map(|repo| main_checkout(&repo))
        .collect()
}

fn temp_folder() -> PathBuf {
    let set = env::temp_dir();
    if set.as_os_str().is_empty() {
        return realpath(Path::new("/tmp"));
    }
    realpath(&set)
}

fn scratch_worktree(path: &Path) -> bool {
    let temp = temp_folder();
    let mut folder = realpath(path);
    while folder != temp && folder.starts_with(&temp) {
        let dot_git = folder.join(".git");
        if dot_git.exists() {
            return dot_git.is_file();
        }
        folder.pop();
    }
    false
}

fn in_run_data(path: &Path, settings: &Settings) -> bool {
    let set = settings.values["runData"].as_str();
    let folder = set
        .filter(|folder| !folder.is_empty())
        .and_then(|_| settings.run_data().ok());
    folder.is_some_and(|folder| realpath(path).starts_with(realpath(&folder)))
}

struct Judged<'a> {
    request: &'a Request<'a>,
    keys: BTreeSet<String>,
    warnings: Vec<String>,
}

impl Judged<'_> {
    fn find_keys(&mut self, text: &str, settings: &Settings) {
        let pattern = settings.values["tracker"]["keyPattern"].as_str();
        let Some(pattern) = pattern.filter(|pattern| !pattern.is_empty()) else {
            return;
        };
        let Ok(keys) = Regex::new(&format!(r"\b(?:{pattern})\b")) else {
            log::note("run-guard", &Fault::new("BadPattern", "read-pattern"), "");
            self.warnings.push(BAD_PATTERN.to_string());
            return;
        };
        let own_group = usize::from(keys.captures_len() == 2);
        let found = keys.captures_iter(text);
        let found = found.filter_map(|key| Some(key.get(own_group)?.as_str().to_string()));
        self.keys.extend(found);
    }

    fn keys(&self) -> Vec<String> {
        self.keys.iter().cloned().collect()
    }

    fn verdict(self, denial: Option<Denial>) -> Verdict {
        let warning = (!self.warnings.is_empty()).then(|| self.warnings.join("\n"));
        Verdict {
            warning,
            ..Verdict::of(denial)
        }
    }

    fn place(&mut self, folder: &Path, changed: Option<&Path>) -> Result<Place, Fault> {
        let found = project(folder)?;
        if let Some(warning) = found.warning {
            if !self.warnings.contains(&warning) {
                self.warnings.push(warning);
            }
        }
        let Some(settings) = found.settings else {
            return Ok(Place::Outside);
        };
        let repos = workflow_repos(self.request.asked.core.as_deref());
        if repos.contains(&settings.main) {
            return Ok(Place::Exempt);
        }
        let aside =
            changed.is_some_and(|file| in_run_data(file, &settings) || scratch_worktree(file));
        Ok(if aside { Place::Aside } else { Place::Code })
    }

    fn commit(&mut self, call: &Call) -> Result<Option<Denial>, Fault> {
        let mut denials = Vec::new();
        for folder in &call.commits_in {
            let place = self.place(folder, None)?;
            denials.extend(policy::commit_denial(place, &self.keys()));
        }
        Ok(denials.into_iter().next())
    }

    fn grill(&mut self, call: &Call, asked: &str) -> Result<Option<Denial>, Fault> {
        let found = project(&call.folder)?;
        self.warnings.extend(found.warning);
        if let Some(settings) = found.settings {
            self.find_keys(asked, &settings);
        }
        Ok(policy::grill_denial(&self.keys()))
    }

    fn denial(&mut self, call: &Call) -> Result<Option<Denial>, Fault> {
        if let Some(file) = &call.changes {
            let place = self.place(file, Some(file))?;
            return Ok(policy::change_denial(place, &self.keys()));
        }
        if !call.commits_in.is_empty() {
            return self.commit(call);
        }
        match &call.grill {
            Some(asked) => self.grill(call, asked),
            None => Ok(None),
        }
    }
}

fn read_marker(session: &str) -> Result<Value, Fault> {
    let text = match fs::read_to_string(marker::path(session)) {
        Ok(text) => text,
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(json!({})),
        Err(_) => "unreadable".to_string(),
    };
    let Ok(marker) = json::read(&text) else {
        let fault = Fault::new("NotJson", "read-marker");
        log::note("run-guard", &fault, &format!("{session}.json: "));
        return Ok(json!({}));
    };
    if marker.is_object() {
        return Ok(marker);
    }
    Err(Fault::new("NotAnObject", "read-marker"))
}

fn add_keys(marker: &mut Map<String, Value>, found: &BTreeSet<String>) {
    let known = marker.get("keys").and_then(Value::as_array);
    let known = known.into_iter().flatten().filter_map(Value::as_str);
    let mut keys: BTreeSet<String> = known.map(ToString::to_string).collect();
    keys.extend(found.iter().cloned());
    marker.insert("keys".into(), json!(keys));
}

fn record_said(session: &str, prompt: &str) -> Result<(), Fault> {
    if wrote_brief(prompt) {
        return Ok(());
    }
    let said = policy::lifting(prompt);
    let typed: Vec<Value> = said
        .overrides
        .into_iter()
        .map(|(guard, reason)| json!({"guard": guard, "reason": reason}))
        .collect();
    if !typed.is_empty() {
        marker::update(session, |marker| {
            let waiting = marker.entry("overrides").or_insert_with(|| json!([]));
            if let Some(waiting) = waiting.as_array_mut() {
                waiting.extend(typed);
            }
        })?;
    }
    if said.adhoc {
        marker::update(session, |marker| {
            marker.insert("adhoc".into(), true.into());
        })?;
    }
    Ok(())
}

fn on_prompt(mut judged: Judged, session: &str) -> Result<Verdict, Fault> {
    let prompt = judged.request.event["prompt"].as_str().unwrap_or_default();
    record_said(session, prompt)?;
    let found = project(&judged.request.folder)?;
    judged.warnings.extend(found.warning);
    if let Some(settings) = found.settings {
        judged.find_keys(prompt, &settings);
    }
    if !judged.keys.is_empty() {
        marker::update(session, |marker| add_keys(marker, &judged.keys))?;
    }
    Ok(judged.verdict(None))
}

fn on_tool(mut judged: Judged, session: &str) -> Result<Verdict, Fault> {
    let request = judged.request;
    let call = (request.host.call)(&request.event, &request.folder)?;
    if !call.run_watches {
        return Ok(Verdict::default());
    }
    if let Some(words) = &call.words {
        let asks = words.iter().any(|text| !policy::overrides(text).is_empty());
        return Ok(judged.verdict(policy::message_denial(words, asks)));
    }
    let marker = read_marker(session)?;
    if policy::joined(&marker) {
        return Ok(Verdict::default());
    }
    let keys = marker["keys"].as_array().into_iter().flatten();
    judged.keys = keys
        .filter_map(Value::as_str)
        .map(ToString::to_string)
        .collect();
    let denial = judged.denial(&call)?;
    Ok(judged.verdict(denial))
}

pub fn verdict(request: &Request) -> Result<Verdict, Fault> {
    let named = |id: &&str| id.chars().all(crate::runs::in_run_name);
    let Some(session) = request.session().filter(named) else {
        return Ok(Verdict::default());
    };
    let judged = Judged {
        request,
        keys: BTreeSet::new(),
        warnings: Vec::new(),
    };
    if super::is_prompt(&request.event) {
        return on_prompt(judged, session);
    }
    on_tool(judged, session)
}
