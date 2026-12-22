use std::io::ErrorKind;
use std::path::Path;

const LOWEST_LEVEL: [(&str, u32); 3] = [("layer", 1), ("merge", 1), ("pr-ready", 2)];

pub fn waits(checkpoint: &str, level: u32) -> bool {
    LOWEST_LEVEL
        .iter()
        .find(|(name, _)| *name == checkpoint)
        .is_none_or(|(_, lowest)| level < *lowest)
}

pub fn level(ledger: &Path) -> Result<u32, String> {
    let text = match std::fs::read_to_string(ledger) {
        Ok(text) => text,
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(0),
        Err(e) => return Err(format!("can't read {}: {e}", ledger.display())),
    };
    text.split_once("**Current autonomy level: ")
        .and_then(|(_, rest)| rest.split_once(".**"))
        .and_then(|(digits, _)| digits.parse().ok())
        .ok_or_else(|| {
            format!(
                "{} has no '**Current autonomy level: N.**' line",
                ledger.display()
            )
        })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::repo::testing::scratch;

    #[test]
    fn the_level_is_read_from_the_ledger_and_is_zero_without_one() {
        let dir = scratch("level");
        assert_eq!(level(&dir.join("grades.md")), Ok(0));
        std::fs::write(dir.join("grades.md"), "x\n**Current autonomy level: 2.**\n").unwrap();
        assert_eq!(level(&dir.join("grades.md")), Ok(2));
    }

    #[test]
    fn a_ledger_that_does_not_say_is_an_error() {
        let dir = scratch("nolevel");
        std::fs::write(dir.join("grades.md"), "nothing\n").unwrap();
        assert!(level(&dir.join("grades.md")).is_err());
        assert!(level(&dir).unwrap_err().starts_with("can't read"));
    }
}
