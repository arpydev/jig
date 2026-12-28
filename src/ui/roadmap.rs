use super::routes::Reply;
use std::ffi::OsStr;
use std::io::{self, ErrorKind};
use std::path::Path;
use std::process::{Command, Output, Stdio};

const QUERY: &str = "query=query($owner: String!, $name: String!, $endCursor: String) { \
    repository(owner: $owner, name: $name) { \
    milestones(first: 100, orderBy: {field: NUMBER, direction: DESC}) { \
    nodes { title description state } } \
    issues(first: 100, after: $endCursor) { pageInfo { hasNextPage endCursor } \
    nodes { number title url state milestone { title state } subIssuesSummary { total } \
    blockedBy(first: 50) { nodes { number title url state } } } } } }";

const NOT_INSTALLED: &str =
    "The GitHub CLI, gh, isn't installed. Install it from https://cli.github.com, then reload.";

pub fn read(gh: &OsStr, checkout: &Path) -> Reply {
    let output = Command::new(gh)
        .args(["api", "graphql", "--paginate", "--slurp", "-f", QUERY])
        .args(["-F", "owner={owner}", "-F", "name={repo}"])
        .current_dir(checkout)
        .stdin(Stdio::null())
        .output();
    match output {
        Ok(output) if output.status.success() => Reply::json(output.stdout),
        failed => Reply::text(502, why(failed)),
    }
}

fn why(failed: io::Result<Output>) -> String {
    let said = match failed {
        Ok(output) => String::from_utf8_lossy(&output.stderr).into_owned(),
        Err(e) if e.kind() == ErrorKind::NotFound => return NOT_INSTALLED.into(),
        Err(e) => e.to_string(),
    };
    let says = |words: &str| said.contains(words);
    if says("unknown flag") {
        "This gh is too old to read the roadmap. Update gh, then reload.".into()
    } else if says("git remotes") {
        "This project isn't on GitHub. The roadmap needs a GitHub remote: add one, then reload."
            .into()
    } else if says("gh auth login") {
        "gh isn't logged in. Run `gh auth login`, then reload.".into()
    } else if says("error connecting to") || says("dial tcp") {
        "Can't reach GitHub. Check your connection, then reload.".into()
    } else {
        format!("gh failed: {}", said.lines().next().unwrap_or("no reason"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn asked(case: &str) -> (u16, String) {
        let fixtures = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/roadmap");
        let reply = read(fixtures.join("gh").as_os_str(), &fixtures.join(case));
        (reply.status, String::from_utf8_lossy(&reply.body).into())
    }

    #[test]
    fn every_page_gh_reads_is_passed_on() {
        assert_eq!(asked("ok"), (200, "[{\"page\":1},{\"page\":2}]\n".into()));
    }

    #[test]
    fn a_failure_says_which_and_what_to_do() {
        for (case, said) in [
            ("old-gh", "Update gh"),
            ("logged-out", "Run `gh auth login`"),
            ("offline", "Check your connection"),
            ("no-remote", "isn't on GitHub"),
            ("other-host", "isn't on GitHub"),
            ("other", "GraphQL: something else"),
        ] {
            let (status, body) = asked(case);
            assert_eq!(status, 502, "{case}");
            assert!(body.contains(said), "{case}: {body}");
        }
    }

    #[test]
    fn a_missing_gh_says_to_install_it() {
        let reply = read("/no/such/gh".as_ref(), Path::new("."));
        assert_eq!(reply.status, 502);
        assert!(String::from_utf8_lossy(&reply.body).contains("cli.github.com"));
    }
}
