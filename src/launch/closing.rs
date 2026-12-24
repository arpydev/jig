use super::{Host, Launch, Launcher, Mode, STAGE};
use crate::policy::stage_over;
use crate::runs;
use std::fs;
use std::path::PathBuf;
use std::process::{Child, Command, ExitStatus};
use std::time::{Duration, Instant};

const POLL: Duration = Duration::from_millis(100);
const TIME_TO_CLOSE: Duration = Duration::from_secs(10);

fn close(child: &mut Child) -> std::io::Result<ExitStatus> {
    Command::new("kill")
        .args(["-TERM", &child.id().to_string()])
        .status()?;
    let asked = Instant::now();
    while asked.elapsed() < TIME_TO_CLOSE {
        if let Some(status) = child.try_wait()? {
            return Ok(status);
        }
        std::thread::sleep(POLL);
    }
    child.kill()?;
    child.wait()
}

impl Launcher {
    pub(super) fn turn_ended_file(&self, launch: &Launch) -> Option<PathBuf> {
        let is_stage = launch.ask.mode == Mode::Interactive && launch.ask.role == STAGE;
        is_stage.then(|| self.records.path(&launch.id).with_extension("turn-ended"))
    }

    fn stage_ended(&self, host: &dyn Host, launch: &Launch) -> bool {
        let Some(run) = &launch.ask.run else {
            return false;
        };
        let state = runs::ticket(&self.records.runs, run);
        state.is_ok_and(|state| {
            state["finished"].is_string()
                || self
                    .known_session(host, launch)
                    .is_ok_and(|session| stage_over(&state, &session))
        })
    }

    pub(super) fn wait(
        &self,
        host: &dyn Host,
        launch: &Launch,
        child: &mut Child,
    ) -> std::io::Result<ExitStatus> {
        let Some(turn_ended) = &launch.turn_ended else {
            return child.wait();
        };
        loop {
            let status = child.try_wait()?;
            let ended = fs::remove_file(turn_ended).is_ok();
            if let Some(status) = status {
                return Ok(status);
            }
            if ended && self.stage_ended(host, launch) {
                return close(child);
            }
            std::thread::sleep(POLL);
        }
    }
}
