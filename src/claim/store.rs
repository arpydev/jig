use crate::runs;
use serde_json::Value;
use std::fs::{self, File};
use std::io::{self, Write as _};
use std::path::{Path, PathBuf};

pub struct Locked {
    pub state: Value,
    pub lock: File,
    path: PathBuf,
}

fn write(path: &Path, state: &Value) -> io::Result<()> {
    let mut name = path.as_os_str().to_owned();
    name.push(".tmp");
    let mut file = File::create(&name)?;
    file.write_all(serde_json::to_string_pretty(state)?.as_bytes())?;
    file.sync_all()?;
    fs::rename(&name, path)
}

impl Locked {
    pub fn open(folder: &Path, run: &str) -> Result<Locked, String> {
        runs::spec(folder, run)?;
        let path = folder.join(format!("{run}-state.lock"));
        let lock = File::options()
            .append(true)
            .create(true)
            .open(&path)
            .and_then(|file| file.lock().map(|()| file))
            .map_err(|e| format!("can't lock {}: {e}", path.display()))?;
        Ok(Locked {
            state: runs::spec(folder, run)?,
            lock,
            path: folder.join(format!("{run}-state.json")),
        })
    }

    pub fn save(&self) -> Result<(), String> {
        write(&self.path, &self.state)
            .map_err(|e| format!("can't save {}: {e}", self.path.display()))
    }
}
