use super::{agents, session, spec};
use serde_json::Value;
use std::fs::{self, File};
use std::io::{self, Write as _};
use std::path::{Path, PathBuf};

pub struct Locked {
    pub state: Value,
    pub lock: File,
    folder: PathBuf,
    run: String,
}

pub fn replace(path: &Path, text: impl AsRef<[u8]>) -> io::Result<()> {
    let mut name = path.as_os_str().to_owned();
    name.push(".tmp");
    let mut file = File::create(&name)?;
    file.write_all(text.as_ref())?;
    file.sync_all()?;
    fs::rename(&name, path)
}

pub fn lock(folder: &Path, name: &str) -> Result<File, String> {
    let path = folder.join(name);
    File::options()
        .append(true)
        .create(true)
        .open(&path)
        .and_then(|file| file.lock().map(|()| file))
        .map_err(|e| format!("can't lock {}: {e}", path.display()))
}

impl Locked {
    pub fn open(folder: &Path, run: &str) -> Result<Locked, String> {
        spec(folder, run)?;
        let lock = lock(folder, &format!("{run}-state.lock"))?;
        Ok(Locked {
            state: spec(folder, run)?,
            lock,
            folder: folder.to_path_buf(),
            run: run.to_string(),
        })
    }

    pub fn file(&self, name: &str) -> PathBuf {
        self.folder.join(format!("{}-{name}", self.run))
    }

    pub fn join(&mut self) -> Result<(), String> {
        let state_file = self.file("state.json");
        session::join(&mut self.state, &state_file)
    }

    fn write(&self, name: &str, text: &str) -> Result<(), String> {
        let path = self.file(name);
        replace(&path, text).map_err(|e| format!("can't save {}: {e}", path.display()))
    }

    pub fn save(&self) -> Result<(), String> {
        self.write("state.json", &format!("{:#}", self.state))
    }

    pub fn save_with_agents(&self) -> Result<(), String> {
        self.write("agents.md", &agents::file(&self.run, &self.state))?;
        self.save()
    }
}
