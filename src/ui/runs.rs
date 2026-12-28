use super::routes::Reply;
use crate::status::{listing, Status};
use std::path::Path;

pub fn list(checkout: &Path) -> Reply {
    match listing(checkout) {
        Ok(runs) => Reply::json(runs.to_string().into_bytes()),
        Err(why) => Reply::text(500, why),
    }
}

pub fn one(checkout: &Path, run: &str) -> Reply {
    match Status::read(checkout, run, false) {
        Ok(status) => Reply::json(status.json().to_string().into_bytes()),
        Err(why) => Reply::text(404, why),
    }
}
