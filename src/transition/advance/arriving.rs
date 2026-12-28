use super::{add_once, list};
use crate::cli::VERSION;
use serde_json::{json, Map, Value};

pub fn arrive(state: &mut Value, session: &str, phase: &str) {
    if !state["phases_of"].is_object() {
        state["phases_of"] = json!(Map::new());
    }
    add_once(list(&mut state["phases_of"], session), phase);
    note_version(state, phase);
}

fn note_version(state: &mut Value, phase: &str) {
    let Some(versions) = state.get_mut("jigVersions").and_then(Value::as_array_mut) else {
        return;
    };
    if versions
        .last()
        .is_none_or(|last| last["version"] != VERSION)
    {
        versions.push(json!({"version": VERSION, "phase": phase}));
    }
}
