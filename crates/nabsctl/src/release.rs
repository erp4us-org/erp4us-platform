//! Release names: platform CI tags every commit on main that changes images.lock with
//! `YYYY.MM.DD.N` and puts the release's `Changelog:` lines into the annotated tag. The
//! host reads them from its platform checkout with Git; services never phone home.

use std::{
    path::Path,
    process::{Command, Stdio},
};

use serde::Serialize;

const MATCH: &str = "[0-9][0-9][0-9][0-9].[0-9]*.[0-9]*.[0-9]*";
/// Release notes the agent reports at most.
const MAX_NOTES: usize = 20;
const MAX_CHANGES: usize = 100;
const MAX_TEXT: usize = 300;

/// `YYYY.MM.DD.N` as numbers, so that `2026.12.15.10` sorts after `2026.12.15.9`.
pub fn parse(name: &str) -> Option<(u16, u8, u8, u16)> {
    let mut parts = name.split('.');
    let mut next = |max: usize| {
        parts
            .next()
            .filter(|part| {
                !part.is_empty() && part.len() <= max && part.bytes().all(|b| b.is_ascii_digit())
            })
            .map(str::to_owned)
    };
    let year = next(4).filter(|year| year.len() == 4)?.parse().ok()?;
    let month = next(2)?
        .parse()
        .ok()
        .filter(|month| (1..=12).contains(month))?;
    let day = next(2)?.parse().ok().filter(|day| (1..=31).contains(day))?;
    let number = next(4)?.parse().ok().filter(|number| *number >= 1)?;
    parts.next().is_none().then_some((year, month, day, number))
}

/// `candidate` is a release and newer than `installed` (or nothing is installed by name).
pub fn newer(candidate: &str, installed: Option<&str>) -> bool {
    match (parse(candidate), installed.and_then(parse)) {
        (Some(candidate), Some(installed)) => candidate > installed,
        (Some(_), None) => installed.is_none(),
        _ => false,
    }
}

fn git(platform: &Path, args: &[&str]) -> Option<String> {
    let output = Command::new("git")
        .arg("-C")
        .arg(platform)
        .args(args)
        .env("GIT_TERMINAL_PROMPT", "0")
        .stdin(Stdio::null())
        .stderr(Stdio::null())
        .output()
        .ok()?;
    output
        .status
        .success()
        .then(|| String::from_utf8(output.stdout).ok())
        .flatten()
}

/// The newest release tag reachable from `revision`.
fn described(platform: &Path, revision: &str) -> Option<String> {
    let name = git(
        platform,
        &[
            "describe",
            "--tags",
            "--abbrev=0",
            "--match",
            MATCH,
            revision,
        ],
    )?;
    let name = name.trim();
    parse(name).map(|_| name.to_owned())
}

/// The release the platform checkout is at: its newest release tag, provided images.lock
/// (committed or not) still equals that release's. Otherwise, or without Git, none.
pub fn checkout(platform: &Path) -> Option<String> {
    let name = described(platform, "HEAD")?;
    git(platform, &["diff", "--quiet", &name, "--", "images.lock"]).map(|_| name)
}

/// Fetch platform main and return its newest release. None when the host cannot check.
pub fn fetch_latest(platform: &Path) -> Option<String> {
    git(
        platform,
        &[
            "-c",
            "http.lowSpeedLimit=1000",
            "-c",
            "http.lowSpeedTime=30",
            "fetch",
            "--quiet",
            "--tags",
            "origin",
            "main",
        ],
    )?;
    described(platform, "FETCH_HEAD")
}

/// images.lock as the named release pinned it.
pub fn lock_text(platform: &Path, name: &str) -> Option<String> {
    parse(name)?;
    git(
        platform,
        &["show", &format!("refs/tags/{name}:images.lock")],
    )
}

/// One `Changelog:` line of a release, grouped by service or `ui`.
#[derive(Debug, PartialEq, Eq, Serialize)]
pub struct Change {
    pub group: String,
    pub text: String,
}

#[derive(Debug, PartialEq, Eq, Serialize)]
pub struct Notes {
    pub release: String,
    pub changes: Vec<Change>,
}

/// The lines `- group: text` of a release tag's message.
pub fn parse_notes(message: &str) -> Vec<Change> {
    message
        .lines()
        .filter_map(|line| {
            let (group, text) = line.strip_prefix("- ")?.split_once(": ")?;
            let text = text.trim();
            let valid_group = group.len() <= 63
                && group.starts_with(|c: char| c.is_ascii_lowercase())
                && group
                    .bytes()
                    .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-');
            (valid_group
                && !text.is_empty()
                && text.chars().count() <= MAX_TEXT
                && !text.chars().any(char::is_control))
            .then(|| Change {
                group: group.to_owned(),
                text: text.to_owned(),
            })
        })
        .take(MAX_CHANGES)
        .collect()
}

/// Notes of the installed release and of every newer one up to `latest`, newest first.
pub fn notes(platform: &Path, installed: Option<&str>, latest: Option<&str>) -> Vec<Notes> {
    let Some(newest) = latest.or(installed).and_then(parse) else {
        return Vec::new();
    };
    let oldest = installed.and_then(parse).unwrap_or(newest);
    let Some(list) = git(platform, &["tag", "--list", MATCH]) else {
        return Vec::new();
    };
    let mut names: Vec<(_, &str)> = list
        .lines()
        .filter_map(|name| parse(name).map(|key| (key, name)))
        .filter(|(key, _)| (oldest..=newest).contains(key))
        .collect();
    names.sort_unstable_by_key(|(key, _)| std::cmp::Reverse(*key));
    names
        .into_iter()
        .take(MAX_NOTES)
        .map(|(_, name)| Notes {
            release: name.to_owned(),
            changes: git(platform, &["tag", "--list", "--format=%(contents)", name])
                .map(|message| parse_notes(&message))
                .unwrap_or_default(),
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn names_compare_as_numbers() {
        assert_eq!(parse("2026.12.15.2"), Some((2026, 12, 15, 2)));
        for bad in [
            "2026.12.15",
            "v2026.12.15.2",
            "2026.13.15.1",
            "2026.12.15.0",
            "26.12.15.1",
            "2026.12.15.1.1",
            "nabsctl-latest",
        ] {
            assert_eq!(parse(bad), None, "{bad}");
        }
        assert!(newer("2026.12.15.10", Some("2026.12.15.9")));
        assert!(newer("2027.1.1.1", Some("2026.12.31.4")));
        assert!(!newer("2026.12.15.2", Some("2026.12.15.2")));
        assert!(!newer("2026.12.15.1", Some("2026.12.15.2")));
        assert!(newer("2026.12.15.1", None));
        assert!(!newer("latest", None));
    }

    #[test]
    fn notes_keep_only_well_formed_lines() {
        let message = "Release 2026.12.16.1\n\n- sales: Orders show the open rest.\n\
                       - ui: Lists remember the sort order.\n- Bad: x\nnot a change\n- ui:\n";
        assert_eq!(
            parse_notes(message),
            vec![
                Change {
                    group: "sales".into(),
                    text: "Orders show the open rest.".into()
                },
                Change {
                    group: "ui".into(),
                    text: "Lists remember the sort order.".into()
                },
            ]
        );
    }

    #[test]
    fn a_checkout_is_at_a_release_while_its_images_lock_is_unchanged() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path();
        let run = |args: &[&str]| {
            let status = Command::new("git")
                .arg("-C")
                .arg(path)
                .args(["-c", "user.name=Test", "-c", "user.email=test@example.com"])
                .args(args)
                .stdout(Stdio::null())
                .status()
                .unwrap();
            assert!(status.success(), "{args:?}");
        };
        run(&["init", "--quiet"]);
        std::fs::write(path.join("images.lock"), "ui=one\n").unwrap();
        run(&["add", "images.lock"]);
        run(&["commit", "--quiet", "-m", "first"]);
        assert_eq!(checkout(path), None);
        run(&["tag", "-a", "2026.12.15.1", "-m", "Release\n\n- ui: First."]);
        run(&["commit", "--quiet", "--allow-empty", "-m", "docs"]);
        assert_eq!(checkout(path).as_deref(), Some("2026.12.15.1"));
        std::fs::write(path.join("images.lock"), "ui=two\n").unwrap();
        assert_eq!(checkout(path), None);
        run(&["commit", "--quiet", "-am", "pin"]);
        run(&[
            "tag",
            "-a",
            "2026.12.15.2",
            "-m",
            "Release\n\n- sales: Second.",
        ]);
        assert_eq!(checkout(path).as_deref(), Some("2026.12.15.2"));
        assert_eq!(lock_text(path, "2026.12.15.1").as_deref(), Some("ui=one\n"));
        let notes = notes(path, Some("2026.12.15.1"), Some("2026.12.15.2"));
        let names: Vec<_> = notes.iter().map(|notes| notes.release.as_str()).collect();
        assert_eq!(names, ["2026.12.15.2", "2026.12.15.1"]);
        assert_eq!(notes[0].changes[0].group, "sales");
        assert_eq!(super::notes(path, Some("2026.12.15.2"), None).len(), 1);
        assert_eq!(fetch_latest(path), None);
    }
}
