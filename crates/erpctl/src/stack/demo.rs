//! `erpctl demo-data`: load the Backend's synthetic seed into the installation's empty
//! company through the owner APIs, and apply roles and users from an operator file.
//!
//! The seed ships in the Master Data image; it runs in a one-off Python container on the
//! stack's network as a temporary administrator that exists only for this run (a Registry
//! user with a random password and a Keycloak client that the runner deletes again). What a
//! demo looks like (profile, roles, users, passwords) is the operator's configuration.

use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
    io::{Read, Write},
    path::{Path, PathBuf},
    process::Stdio,
};

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use super::{
    AccessCommand, ORGANIZATION, Stack, StackError, TENANT, access, generate::random_hex, run,
};

const SEED_IN_IMAGE: &str = "master-data:/opt/erp4us/seed/.";
const RUNNER: &str = "infrastructure/seed/run_seed.py";
/// Exit status of the seed when the company already has data of its own.
const NOT_EMPTY: i32 = 3;
const USERS_FILE_LIMIT: u64 = 64 * 1024;
const PASSWORD_LIMIT: u64 = 1024;

/// A profile of the Backend seed (tools/seed in erp4us).
#[derive(Clone, Copy, Debug, PartialEq, Eq, clap::ValueEnum, Serialize)]
#[serde(rename_all = "kebab-case")]
pub enum SeedProfile {
    MachineBuilder,
    SmallShop,
}

impl SeedProfile {
    fn name(self) -> &'static str {
        match self {
            Self::MachineBuilder => "machine-builder",
            Self::SmallShop => "small-shop",
        }
    }
}

/// What `demo-data` did.
#[derive(Serialize)]
pub struct DemoReport {
    pub profile: SeedProfile,
    /// `loaded` or `already_loaded`.
    pub state: String,
    /// The seed's own summary: counts of what it created.
    pub seed: Value,
    pub roles: Vec<Applied>,
    pub users: Vec<Applied>,
}

#[derive(Debug, PartialEq, Eq, Serialize)]
pub struct Applied {
    pub name: String,
    /// `created`, `changed`, `unchanged` or `exists`.
    pub outcome: String,
}

/// The operator file of `demo-data --users`.
#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct UsersFile {
    #[serde(default)]
    pub(crate) roles: Vec<RoleSpec>,
    #[serde(default)]
    pub(crate) users: Vec<UserSpec>,
}

/// A role: per permission area (`*` for every other area) `all`, `read` (the permissions
/// whose ID ends in `.read`) or `none`, plus single permissions.
#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct RoleSpec {
    pub(crate) name: String,
    #[serde(default)]
    pub(crate) areas: BTreeMap<String, Grant>,
    #[serde(default)]
    pub(crate) permissions: Vec<String>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "lowercase")]
pub(crate) enum Grant {
    All,
    Read,
    None,
}

/// A user with roles (names or IDs) and a password file next to the users file.
#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct UserSpec {
    pub(crate) email: String,
    pub(crate) first_name: String,
    pub(crate) last_name: String,
    #[serde(default)]
    pub(crate) roles: Vec<String>,
    pub(crate) password_file: PathBuf,
}

fn invalid(detail: impl Into<String>) -> StackError {
    StackError::UsersFile(detail.into())
}

/// Read and check the users file and every password it names before anything changes.
pub(crate) fn read_users(path: &Path) -> Result<(UsersFile, Vec<String>), StackError> {
    let text = read_small(path, USERS_FILE_LIMIT)?;
    let file: UsersFile = serde_json::from_str(&text).map_err(|error| {
        invalid(format!(
            "{} is not a users file (line {}, column {})",
            path.display(),
            error.line(),
            error.column()
        ))
    })?;
    let base = path.parent().unwrap_or(Path::new("."));
    let passwords = file
        .users
        .iter()
        .map(|user| {
            let password_file = base.join(&user.password_file);
            let metadata = fs::symlink_metadata(&password_file)
                .map_err(|_| invalid(format!("cannot read {}", password_file.display())))?;
            if !metadata.is_file() || !crate::config::private(&metadata) {
                return Err(invalid(format!(
                    "{} must be a private file (mode 600) of the operator",
                    password_file.display()
                )));
            }
            let password = read_small(&password_file, PASSWORD_LIMIT)?;
            let password = password.trim_end_matches(['\r', '\n']).to_owned();
            if password.chars().count() < 12 || password.contains(['\r', '\n']) {
                return Err(invalid(format!(
                    "the password of {} needs one line of at least 12 characters",
                    user.email
                )));
            }
            Ok(password)
        })
        .collect::<Result<_, _>>()?;
    Ok((file, passwords))
}

fn read_small(path: &Path, limit: u64) -> Result<String, StackError> {
    let mut text = String::new();
    fs::File::open(path)
        .and_then(|file| file.take(limit + 1).read_to_string(&mut text))
        .map_err(|_| invalid(format!("cannot read {}", path.display())))?;
    if text.len() as u64 > limit {
        return Err(invalid(format!("{} is too large", path.display())));
    }
    Ok(text)
}

/// The permission IDs of a role spec, from Registry's catalog (`permissions list`).
pub(crate) fn permissions_of(role: &RoleSpec, catalog: &Value) -> Result<Vec<String>, StackError> {
    let areas = catalog["areas"]
        .as_array()
        .ok_or(StackError::RegistryUnavailable)?;
    let known: BTreeSet<&str> = areas
        .iter()
        .filter_map(|area| area["id"].as_str())
        .collect();
    if let Some(unknown) = role
        .areas
        .keys()
        .find(|area| *area != "*" && !known.contains(area.as_str()))
    {
        return Err(invalid(format!(
            "role {}: unknown area {unknown} (known: {})",
            role.name,
            known.into_iter().collect::<Vec<_>>().join(", ")
        )));
    }
    let mut permissions: BTreeSet<String> = role.permissions.iter().cloned().collect();
    for area in areas {
        let id = area["id"].as_str().unwrap_or_default();
        let grant = role
            .areas
            .get(id)
            .or_else(|| role.areas.get("*"))
            .copied()
            .unwrap_or(Grant::None);
        let ids = area["permissions"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(|permission| permission["id"].as_str());
        permissions.extend(
            ids.filter(|permission| match grant {
                Grant::All => true,
                Grant::Read => permission.ends_with(".read"),
                Grant::None => false,
            })
            .map(str::to_owned),
        );
    }
    Ok(permissions.into_iter().collect())
}

/// Role IDs for names or IDs, from `roles list`.
pub(crate) fn role_ids(wanted: &[String], roles: &Value) -> Result<Vec<String>, StackError> {
    let roles = roles["roles"]
        .as_array()
        .ok_or(StackError::RegistryUnavailable)?;
    wanted
        .iter()
        .map(|wanted| {
            roles
                .iter()
                .find(|role| {
                    role["id"].as_str() == Some(wanted.as_str())
                        || role["name"]
                            .as_str()
                            .is_some_and(|name| name.to_lowercase() == wanted.to_lowercase())
                })
                .and_then(|role| role["id"].as_str())
                .map(str::to_owned)
                .ok_or_else(|| invalid(format!("unknown role {wanted}")))
        })
        .collect()
}

/// Load the seed profile, then apply the users file.
pub fn demo_data(
    root: &Path,
    platform: &Path,
    profile: SeedProfile,
    users: Option<&Path>,
) -> Result<DemoReport, StackError> {
    let stack = Stack::open(root, platform)?;
    let users = users.map(read_users).transpose()?;
    let selection = stack.selection()?;
    let running = |name: &str| selection.profiles.iter().any(|profile| profile == name);
    if !(running("sales") && running("inventory")) {
        return Err(StackError::ProfilesMissing);
    }
    let runner = stack.platform.join(RUNNER);
    if !runner.is_file() {
        return Err(StackError::MissingPlatformFile(RUNNER));
    }

    let (state, seed) = seed(&stack, profile, &runner)?;
    let (roles, users) = match users {
        Some((file, passwords)) => apply_users(&stack, &file, &passwords)?,
        None => (Vec::new(), Vec::new()),
    };
    Ok(DemoReport {
        profile,
        state,
        seed,
        roles,
        users,
    })
}

/// Run the seed as a temporary administrator that is removed again in every case.
fn seed(stack: &Stack, profile: SeedProfile, runner: &Path) -> Result<(String, Value), StackError> {
    let copy = tempfile::Builder::new()
        .prefix(".demo-seed-")
        .tempdir_in(&stack.dir)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        // The runner reads the copy as another user.
        fs::set_permissions(copy.path(), fs::Permissions::from_mode(0o755))?;
    }
    let selection = stack.selection()?;
    let mut command = stack.compose(&selection);
    command.arg("cp").arg(SEED_IN_IMAGE).arg(copy.path());
    run(command, "cp", std::time::Duration::from_secs(120))?;

    let email = format!("erpctl-seed-{}@{}", random_hex(4)?, stack.install.host);
    let password = random_hex(24)?;
    access::run(
        stack,
        &AccessCommand::AddUser {
            email: email.clone(),
            first_name: "erpctl".into(),
            last_name: "Seed".into(),
            roles: vec!["administrator".into()],
            password: Some(password.clone()),
        },
    )?;
    let outcome = run_seed(stack, profile, runner, copy.path(), &email, &password);
    let removed = access::run(
        stack,
        &AccessCommand::RemoveUser {
            email: email.clone(),
        },
    );
    let outcome = outcome?;
    removed.map_err(|_| {
        StackError::Refused(format!(
            "the data is loaded, but the temporary user {email} is still there; remove it with erpctl user remove --email {email}"
        ))
    })?;
    Ok(outcome)
}

fn run_seed(
    stack: &Stack,
    profile: SeedProfile,
    runner: &Path,
    copy: &Path,
    email: &str,
    password: &str,
) -> Result<(String, Value), StackError> {
    let selection = stack.selection()?;
    let mut command = stack.compose(&selection);
    let mount = |from: &Path, to: &str| format!("{}:{to}:ro", from.display());
    command
        .args(["run", "--rm", "--no-deps", "-T", "--volume"])
        .arg(mount(copy, "/opt/erp4us/seed"))
        .arg("--volume")
        .arg(mount(runner, "/opt/erp4us/run_seed.py"))
        .args(["identity-setup", "python", "-B", "/opt/erp4us/run_seed.py"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit());
    let failed = |error: std::io::Error| match error.kind() {
        std::io::ErrorKind::NotFound => StackError::DockerMissing,
        kind => StackError::Io(kind),
    };
    let mut child = command.spawn().map_err(failed)?;
    let config = json!({
        "username": email,
        "password": password,
        "profile": profile.name(),
        "tenant": TENANT,
        "organization": ORGANIZATION,
    });
    if let Some(mut stdin) = child.stdin.take() {
        // A runner that exits before reading reports through its exit status.
        let _ = writeln!(stdin, "{config}");
    }
    let output = child.wait_with_output().map_err(failed)?;
    match output.status.code() {
        Some(0) => {}
        Some(NOT_EMPTY) => return Err(StackError::CompanyNotEmpty),
        _ => return Err(StackError::Compose("run (demo-data seed)")),
    }
    let summary: Value = String::from_utf8_lossy(&output.stdout)
        .lines()
        .rev()
        .find_map(|line| serde_json::from_str(line).ok())
        .ok_or(StackError::Compose("run (demo-data seed)"))?;
    let state = summary["state"].as_str().unwrap_or("loaded").to_owned();
    Ok((state, summary))
}

/// Apply the roles, then add the users that do not exist yet.
fn apply_users(
    stack: &Stack,
    file: &UsersFile,
    passwords: &[String],
) -> Result<(Vec<Applied>, Vec<Applied>), StackError> {
    let mut roles = Vec::new();
    if !file.roles.is_empty() {
        let catalog = access::run(stack, &AccessCommand::ListPermissions)?;
        for role in &file.roles {
            let permissions = permissions_of(role, &catalog)?;
            let answer = access::run(
                stack,
                &AccessCommand::ApplyRole {
                    name: role.name.clone(),
                    permissions,
                },
            )?;
            roles.push(Applied {
                name: role.name.clone(),
                outcome: answer["outcome"].as_str().unwrap_or("changed").to_owned(),
            });
        }
    }
    let mut users = Vec::new();
    if !file.users.is_empty() {
        let known = access::run(stack, &AccessCommand::ListRoles)?;
        let listed = access::run(stack, &AccessCommand::ListUsers)?;
        let existing: BTreeSet<String> = listed["users"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(|user| user["username"].as_str())
            .map(str::to_lowercase)
            .collect();
        for (user, password) in file.users.iter().zip(passwords) {
            let outcome = if existing.contains(&user.email.to_lowercase()) {
                "exists"
            } else {
                access::run(
                    stack,
                    &AccessCommand::AddUser {
                        email: user.email.clone(),
                        first_name: user.first_name.clone(),
                        last_name: user.last_name.clone(),
                        roles: role_ids(&user.roles, &known)?,
                        password: Some(password.clone()),
                    },
                )?;
                "created"
            };
            users.push(Applied {
                name: user.email.clone(),
                outcome: outcome.to_owned(),
            });
        }
    }
    Ok((roles, users))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn catalog() -> Value {
        json!({"areas": [
            {"id": "sales", "permissions": [{"id": "sales.quotation.read"}, {"id": "sales.quotation.issue"}]},
            {"id": "administration", "permissions": [
                {"id": "registry.users.manage"}, {"id": "platform.logs.read"}]},
        ]})
    }

    fn role(areas: &[(&str, Grant)], permissions: &[&str]) -> RoleSpec {
        RoleSpec {
            name: "Visitor".into(),
            areas: areas
                .iter()
                .map(|(area, grant)| ((*area).to_owned(), *grant))
                .collect(),
            permissions: permissions.iter().map(|p| (*p).to_owned()).collect(),
        }
    }

    #[test]
    fn areas_grant_all_or_only_reading() {
        let everything_but_admin = role(&[("*", Grant::All), ("administration", Grant::Read)], &[]);
        assert_eq!(
            permissions_of(&everything_but_admin, &catalog()).unwrap(),
            [
                "platform.logs.read",
                "sales.quotation.issue",
                "sales.quotation.read"
            ]
        );
        let single = role(&[], &["registry.users.manage"]);
        assert_eq!(
            permissions_of(&single, &catalog()).unwrap(),
            ["registry.users.manage"]
        );
        let none = role(&[("*", Grant::Read), ("sales", Grant::None)], &[]);
        assert_eq!(
            permissions_of(&none, &catalog()).unwrap(),
            ["platform.logs.read"]
        );
        assert!(matches!(
            permissions_of(&role(&[("finance", Grant::All)], &[]), &catalog()),
            Err(StackError::UsersFile(detail)) if detail.contains("unknown area finance")
        ));
    }

    #[test]
    fn users_name_roles_by_name_or_id() {
        let roles = json!({"roles": [
            {"id": "administrator", "name": "Administrator"},
            {"id": "6f1c", "name": "Visitor"},
        ]});
        assert_eq!(
            role_ids(&["visitor".into(), "administrator".into()], &roles).unwrap(),
            ["6f1c", "administrator"]
        );
        assert!(role_ids(&["auditor".into()], &roles).is_err());
    }

    #[cfg(unix)]
    #[test]
    fn users_file_needs_private_password_files() {
        use std::os::unix::fs::PermissionsExt;
        let dir = tempfile::tempdir().unwrap();
        let users = dir.path().join("users.json");
        fs::write(
            &users,
            r#"{"roles": [{"name": "Visitor", "areas": {"*": "all", "administration": "read"}}],
                "users": [{"email": "visitor@example.com", "first_name": "Vera", "last_name": "Visitor",
                           "roles": ["Visitor"], "password_file": "visitor-password"}]}"#,
        )
        .unwrap();
        let password = dir.path().join("visitor-password");
        fs::write(&password, "correct horse battery\n").unwrap();
        fs::set_permissions(&password, fs::Permissions::from_mode(0o644)).unwrap();
        assert!(matches!(read_users(&users), Err(StackError::UsersFile(_))));
        fs::set_permissions(&password, fs::Permissions::from_mode(0o600)).unwrap();
        let (file, passwords) = read_users(&users).unwrap();
        assert_eq!(passwords, ["correct horse battery"]);
        assert_eq!(file.roles[0].areas["administration"], Grant::Read);
        fs::write(&password, "too short\n").unwrap();
        assert!(matches!(read_users(&users), Err(StackError::UsersFile(_))));
    }
}
