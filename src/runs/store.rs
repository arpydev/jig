use super::{agents, session, spec, ticket, Kind};
use serde_json::Value;
use std::fs::{self, File};
use std::io::{self, Write as _};
use std::path::{Path, PathBuf};

pub struct Locked {
    pub state: Value,
    pub lock: File,
    folder: PathBuf,
    run: String,
    kind: Kind,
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
        Locked::read(folder, run, Kind::Spec)
    }

    pub fn ticket(folder: &Path, run: &str) -> Result<Locked, String> {
        Locked::read(folder, run, Kind::Ticket)
    }

    fn read(folder: &Path, run: &str, kind: Kind) -> Result<Locked, String> {
        let saved = match kind {
            Kind::Spec => spec,
            Kind::Ticket => ticket,
        };
        saved(folder, run)?;
        let lock = lock(folder, &format!("{run}-state.lock"))?;
        Ok(Locked {
            state: saved(folder, run)?,
            lock,
            folder: folder.to_path_buf(),
            run: run.to_string(),
            kind,
        })
    }

    pub fn state_file(&self) -> PathBuf {
        self.folder.join(self.kind.file(&self.run))
    }

    pub fn file(&self, name: &str) -> PathBuf {
        self.folder.join(format!("{}-{name}", self.run))
    }

    pub fn join(&mut self) -> Result<(), String> {
        let state_file = self.state_file();
        session::join(&mut self.state, &state_file)
    }

    fn write(path: &Path, text: &str) -> Result<(), String> {
        replace(path, text).map_err(|e| format!("can't save {}: {e}", path.display()))
    }

    pub fn save(&self) -> Result<(), String> {
        Locked::write(&self.state_file(), &format!("{:#}", self.state))
    }

    pub fn save_with_agents(&self) -> Result<(), String> {
        Locked::write(
            &self.file("agents.md"),
            &agents::file(&self.run, &self.state),
        )?;
        self.save()
    }
}
