use super::{project, Fault, Verdict};
use crate::policy::{self, Call};
use crate::repo::{expand_user, realpath};

pub fn verdict(call: &Call) -> Result<Verdict, Fault> {
    let Some(path) = &call.writes_text else {
        return Ok(Verdict::default());
    };
    let Some(kind) = policy::doc_kind(path).filter(|_| !path.exists()) else {
        return Ok(Verdict::default());
    };
    let found = project(path)?;
    let mut verdict = Verdict {
        warning: found.warning,
        ..Verdict::default()
    };
    if let Some(settings) = found.settings {
        let target = settings.values["docs"][kind].as_str();
        if let Some(target) = target.filter(|target| !target.is_empty()) {
            let home = realpath(&settings.main.join(expand_user(target)));
            let denial = policy::docs_denial(path, &settings.main, &home, kind);
            verdict.denials.extend(denial);
        }
    }
    Ok(verdict)
}
