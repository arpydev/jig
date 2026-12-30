use super::routes::Reply;
use serde_json::json;
use std::collections::HashMap;
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read as _, Seek as _};
use std::os::unix::fs::OpenOptionsExt as _;
use std::os::unix::process::CommandExt as _;
use std::path::Path;
use std::process::{self, Child, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex, MutexGuard, PoisonError};
use std::{env, thread};

enum Action {
    Running,
    Done { ok: bool, said: String },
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
        Some(Action::Done { ok, said }) => json!({"state": "done", "ok": ok, "said": said}),
    };
    Reply::json(body.to_string().into_bytes())
}

fn failed(why: &io::Error) -> Action {
    Action::Done {
        ok: false,
        said: format!("jig ui couldn't run the command: {why}"),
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

fn start(checkout: &Path, run: &str) -> io::Result<(Child, File)> {
    let said = scratch()?;
    let child = Command::new(env::current_exe()?)
        .args(["resume", "--background", "--", run])
        .current_dir(checkout)
        .stdin(Stdio::null())
        .stdout(said.try_clone()?)
        .stderr(said.try_clone()?)
        .process_group(0)
        .spawn()?;
    Ok((child, said))
}

fn finished(mut child: Child, mut said: File) -> io::Result<Action> {
    let status = child.wait()?;
    let mut bytes = Vec::new();
    said.rewind()?;
    said.read_to_end(&mut bytes)?;
    Ok(Action::Done {
        ok: status.success(),
        said: String::from_utf8_lossy(&bytes).trim().to_string(),
    })
}

impl Actions {
    pub fn resume(&self, checkout: &Path, run: &str) -> Reply {
        let mut runs = held(&self.runs);
        if !matches!(runs.get(run), Some(Action::Running)) {
            let action = match start(checkout, run) {
                Ok((child, said)) => {
                    self.wait(run.to_string(), child, said);
                    Action::Running
                }
                Err(why) => failed(&why),
            };
            runs.insert(run.to_string(), action);
        }
        told(runs.get(run))
    }

    pub fn status(&self, run: &str) -> Reply {
        told(held(&self.runs).get(run))
    }

    fn wait(&self, run: String, child: Child, said: File) {
        let runs = Arc::clone(&self.runs);
        thread::spawn(move || {
            let action = finished(child, said).unwrap_or_else(|why| failed(&why));
            held(&runs).insert(run, action);
        });
    }
}
