use super::routes::Reply;
use crate::repo::Settings;
use crate::runs::saved;
use serde_json::{json, Value};
use std::collections::HashMap;
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read as _, Seek as _};
use std::os::unix::fs::OpenOptionsExt as _;
use std::os::unix::process::CommandExt as _;
use std::path::{Path, PathBuf};
use std::process::{self, Child, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex, MutexGuard, PoisonError};
use std::{env, thread};

enum Action {
    Running,
    Done {
        ok: bool,
        said: String,
        left_at: Option<Value>,
    },
}

type Runs = Arc<Mutex<HashMap<String, Action>>>;

#[derive(Default)]
pub struct Actions {
    runs: Runs,
}

fn held(runs: &Runs) -> MutexGuard<'_, HashMap<String, Action>> {
    runs.lock().unwrap_or_else(PoisonError::into_inner)
}

fn told(action: Option<&Action>) -> Reply {
    let body = match action {
        None => json!({"state": "idle"}),
        Some(Action::Running) => json!({"state": "running"}),
        Some(Action::Done { ok, said, .. }) => json!({"state": "done", "ok": ok, "said": said}),
    };
    Reply::json(body.to_string().into_bytes())
}

fn place(checkout: &Path, run: &str) -> Option<Value> {
    let runs = Settings::load(checkout).ok()?.runs().ok()?;
    let (_, state) = saved(&runs, run).ok()??;
    Some(json!([
        state["phase"],
        state["checkpoint"],
        state["finished"],
        state["ended_sessions"]
    ]))
}

fn done(checkout: &Path, run: &str, ended: io::Result<(bool, String)>) -> Action {
    let (ok, said) =
        ended.unwrap_or_else(|why| (false, format!("jig ui couldn't run the command: {why}")));
    Action::Done {
        ok,
        said,
        left_at: place(checkout, run),
    }
}

fn scratch() -> io::Result<File> {
    static NEXT: AtomicU64 = AtomicU64::new(0);
    let number = NEXT.fetch_add(1, Ordering::Relaxed);
    let path = env::temp_dir().join(format!("jig-action-{}-{number}", process::id()));
    let file = OpenOptions::new()
        .read(true)
        .append(true)
        .create_new(true)
        .mode(0o600)
        .open(&path)?;
    fs::remove_file(&path)?;
    Ok(file)
}

fn start(checkout: &Path, run: &str, answer: Option<&str>) -> io::Result<(Child, File)> {
    let said = scratch()?;
    let child = Command::new(env::current_exe()?)
        .args(["resume", "--background"])
        .args(answer.into_iter().flat_map(|message| ["--answer", message]))
        .args(["--", run])
        .current_dir(checkout)
        .stdin(Stdio::null())
        .stdout(said.try_clone()?)
        .stderr(said.try_clone()?)
        .process_group(0)
        .spawn()?;
    Ok((child, said))
}

fn finished(mut child: Child, mut said: File) -> io::Result<(bool, String)> {
    let status = child.wait()?;
    let mut bytes = Vec::new();
    said.rewind()?;
    said.read_to_end(&mut bytes)?;
    let said = String::from_utf8_lossy(&bytes).trim().to_string();
    Ok((status.success(), said))
}

impl Actions {
    pub fn resume(&self, checkout: &Path, run: &str) -> Reply {
        self.begin(checkout, run, None);
        told(held(&self.runs).get(run))
    }

    pub fn running(&self, run: &str) -> bool {
        matches!(held(&self.runs).get(run), Some(Action::Running))
    }

    pub fn begin(&self, checkout: &Path, run: &str, answer: Option<&str>) -> bool {
        let mut runs = held(&self.runs);
        if matches!(runs.get(run), Some(Action::Running)) {
            return false;
        }
        let action = match start(checkout, run, answer) {
            Ok((child, said)) => {
                self.wait(checkout.to_path_buf(), run.to_string(), child, said);
                Action::Running
            }
            Err(why) => done(checkout, run, Err(why)),
        };
        runs.insert(run.to_string(), action);
        true
    }

    pub fn status(&self, checkout: &Path, run: &str) -> Reply {
        let mut runs = held(&self.runs);
        if let Some(Action::Done { left_at, .. }) = runs.get(run) {
            let now = place(checkout, run);
            if now.is_some() && now != *left_at {
                runs.remove(run);
            }
        }
        told(runs.get(run))
    }

    fn wait(&self, checkout: PathBuf, run: String, child: Child, said: File) {
        let runs = Arc::clone(&self.runs);
        thread::spawn(move || {
            let action = done(&checkout, &run, finished(child, said));
            held(&runs).insert(run, action);
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn nothing_more_starts_while_a_run_has_an_action_running() {
        let actions = Actions::default();
        held(&actions.runs).insert("7".to_string(), Action::Running);
        assert!(!actions.begin(Path::new("nowhere"), "7", Some("aa")));
        assert!(actions.running("7") && !actions.running("8"));
    }
}
