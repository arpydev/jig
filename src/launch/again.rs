use super::{check_terminal, Ask, Host, Launch, Launcher, Mode, Status};
use crate::cli::Outcome;

pub const INTERRUPTED: &str ="This session stopped early. Carry on from where it stopped: look at the saved state first, and don't repeat anything already done.";

pub type Session = (&'static dyn Host, String);

pub struct InRun<'a> {
    pub ask: &'a Ask,
    pub named: Option<&'a str>,
    pub usual: Option<&'a str>,
    pub any_role: bool,
    pub over: Vec<&'a str>,
}

fn say(launch: &Launch, ask: &Ask) -> String {
    let words = Launch {
        ask: ask.clone(),
        ..launch.clone()
    };
    words.prompt()
}

fn on(launch: &Launch, named: Option<&str>) -> bool {
    named.is_none_or(|host| host == launch.host)
}

impl Launcher {
    pub fn load(&self, id: &str) -> Result<Launch, String> {
        self.records.load(id)
    }

    pub fn latest(&self, roles: &[&str], named: Option<&str>) -> Result<Option<Launch>, String> {
        self.records.report_unreadable()?;
        let fits = |launch: &Launch| {
            launch.ask.mode == Mode::Interactive
                && launch.status != Status::Failed
                && roles.contains(&launch.ask.role.as_str())
                && on(launch, named)
        };
        let launches = self.records.readable()?.filter(fits);
        Ok(launches.max_by_key(|launch| launch.started))
    }

    pub fn holds(&self, launch: &Launch, (host, session): &Session) -> bool {
        launch.host == host.name()
            && self
                .known_session(*host, launch)
                .is_ok_and(|known| known == *session)
    }

    pub fn opened_one_of(&self, sessions: &[&str]) -> Result<bool, String> {
        let Some(id) = self.opened.borrow().clone() else {
            return Ok(false);
        };
        let launch = self.records.load(&id)?;
        let session = self.known_session(self.host(&launch.host)?, &launch)?;
        Ok(sessions.contains(&session.as_str()))
    }

    pub fn carry_on(&self, id: &str, ask: &Ask) -> Outcome {
        check_terminal(Mode::Interactive)?;
        let lock = self.records.lock()?;
        let mut launch = self.records.load(id)?;
        if let Some(busy) = self.busy(&launch) {
            return Err(format!("launch {id} {busy}").into());
        }
        let mut words = say(&launch, ask);
        if launch.ask.mode == Mode::Background {
            launch.ask.mode = Mode::Interactive;
            launch.result = None;
            words += &launch.last_answer();
        }
        self.reopen(self.host(&launch.host)?, launch, lock, Some(&words))
    }

    pub fn open_in_run(&self, work: &InRun) -> Outcome {
        let here = self.session_here(work.named)?;
        let open = self.still_open(work.ask)?;
        if let Some(here) = &here {
            if let Some(launch) = open.iter().find(|launch| self.holds(launch, here)) {
                return Ok(say(launch, work.ask) + "\n");
            }
        }
        if let Some((host, session)) = here {
            self.records.report_unreadable()?;
            self.set_aside(&open)?;
            return self.join(host, session, work.ask);
        }
        check_terminal(Mode::Interactive)?;
        let stopped = self.stopped(work, &open);
        if let Some(launch) = stopped.filter(|launch| launch.folder_is_gone()) {
            let mut ask = work.ask.clone();
            ask.text += &launch.handed_on();
            launch.say_where_next(&ask);
            self.set_aside(&open)?;
            return self.start(&ask, Some(&launch.host), None);
        }
        if let Some(launch) = stopped {
            let same_work = launch.ask.role == work.ask.role;
            let mut ask = if same_work { work.ask } else { &launch.ask }.clone();
            ask.text = format!("{INTERRUPTED}\n\n{}", ask.text);
            return self.carry_on(&launch.id, &ask);
        }
        let host = self.choose(work.named, work.usual)?;
        self.set_aside(&open)?;
        self.start(work.ask, Some(host.name()), None)
    }

    pub(super) fn still_open(&self, ask: &Ask) -> Result<Vec<Launch>, String> {
        let _lock = self.records.lock()?;
        self.open_now(ask)
    }

    pub(super) fn open_now(&self, ask: &Ask) -> Result<Vec<Launch>, String> {
        let ours = |launch: &Launch| {
            launch.ask.mode != Mode::Unattended
                && launch.status == Status::Launched
                && launch.ask.run == ask.run
        };
        Ok(self.records.readable()?.filter(ours).collect())
    }

    pub(super) fn stopped<'a>(&self, work: &InRun, open: &'a [Launch]) -> Option<&'a Launch> {
        let over = |launch: &Launch| {
            let host = self.host(&launch.host);
            host.and_then(|host| self.known_session(host, launch))
                .is_ok_and(|session| work.over.contains(&session.as_str()))
        };
        open.iter()
            .filter(|launch| on(launch, work.named))
            .filter(|launch| work.any_role || launch.ask.role == work.ask.role)
            .filter(|launch| !over(launch))
            .max_by_key(|launch| launch.started)
    }

    pub(super) fn set_aside(&self, launches: &[Launch]) -> Result<(), String> {
        let _lock = self.records.lock()?;
        for known in launches {
            let mut launch = self.records.load(&known.id)?;
            if let Some(busy) = self.busy(&launch) {
                return Err(format!("launch {} {busy}", launch.id));
            }
            launch.status = Status::Ended;
            self.records.save(&launch)?;
        }
        Ok(())
    }
}
