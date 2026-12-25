use super::Fault;
use crate::repo::claude_home;
use std::fs::{self, File};
use std::io::Write as _;
use std::time::{SystemTime, UNIX_EPOCH};

const MAX_BYTES: u64 = 64_000;

fn date(days: u64) -> (u64, u64, u64) {
    let from_march = days + 719_468;
    let era = from_march / 146_097;
    let of_era = from_march % 146_097;
    let year = (of_era - of_era / 1460 + of_era / 36_524 - of_era / 146_096) / 365;
    let of_year = of_era - (365 * year + year / 4 - year / 100);
    let month_from_march = (5 * of_year + 2) / 153;
    let day = of_year - (153 * month_from_march + 2) / 5 + 1;
    let month = (month_from_march + 2) % 12 + 1;
    (year + era * 400 + u64::from(month <= 2), month, day)
}

fn stamp(seconds: u64) -> String {
    let (year, month, day) = date(seconds / 86_400);
    let of_day = seconds % 86_400;
    let (hour, minute, second) = (of_day / 3600, of_day / 60 % 60, of_day % 60);
    format!("{year:04}-{month:02}-{day:02}T{hour:02}:{minute:02}:{second:02}+00:00")
}

pub fn now() -> String {
    let since = SystemTime::now().duration_since(UNIX_EPOCH);
    stamp(since.unwrap_or_default().as_secs())
}

fn append(line: &str) -> std::io::Result<()> {
    let home = claude_home();
    fs::create_dir_all(&home)?;
    let path = home.join("guard-errors.log");
    let full = fs::metadata(&path).is_ok_and(|log| log.len() > MAX_BYTES);
    let mut file = File::options()
        .create(true)
        .write(true)
        .append(!full)
        .truncate(full)
        .open(path)?;
    writeln!(file, "{line}")
}

pub fn note(guard: &str, fault: &Fault, part: &str) -> String {
    let said = fault.said.as_ref().map(|said| format!(": {said}"));
    let line = format!(
        "{guard} gave no answer: {part}{} at {}{}",
        fault.kind,
        fault.step,
        said.unwrap_or_default()
    );
    let _ = append(&format!("{} {line}", now()));
    line
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_time_is_written_in_iso_form_across_a_leap_day() {
        assert_eq!(stamp(0), "1970-01-01T00:00:00+00:00");
        assert_eq!(stamp(951_782_399), "2000-02-28T23:59:59+00:00");
        assert_eq!(stamp(951_782_400), "2000-02-29T00:00:00+00:00");
        assert_eq!(stamp(1_798_199_111), "2026-12-25T11:45:11+00:00");
    }
}
