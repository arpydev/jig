use std::env;
use std::fmt::Write as _;
use std::fs;
use std::path::{Path, PathBuf};

fn folder(name: &str) -> PathBuf {
    PathBuf::from(env::var_os(name).expect("cargo sets this"))
}

fn files(at: &Path, under: &str, out: &mut Vec<(String, PathBuf)>) {
    for entry in fs::read_dir(at).into_iter().flatten().flatten() {
        let path = entry.path();
        let name = format!("{under}/{}", entry.file_name().to_string_lossy());
        if path.is_dir() {
            files(&path, &name, out);
        } else {
            out.push((name, path));
        }
    }
}

fn main() {
    let ui = folder("CARGO_MANIFEST_DIR").join("ui");
    let dist = ui.join("dist");
    let mut found = Vec::new();
    if dist.join("index.html").is_file() {
        files(&dist, "", &mut found);
    }
    found.sort();
    let watched = if found.is_empty() { &ui } else { &dist };
    println!("cargo:rerun-if-changed=build.rs");
    println!("cargo:rerun-if-changed={}", watched.display());
    let mut out = "pub const FILES: &[(&str, &[u8])] = &[\n".to_string();
    for (name, path) in &found {
        let path = path.display().to_string();
        let _ = writeln!(out, "    ({name:?}, include_bytes!({path:?})),");
    }
    out.push_str("];\n");
    fs::write(folder("OUT_DIR").join("page.rs"), out).expect("cargo gives a writable folder");
}
