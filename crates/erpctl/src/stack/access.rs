//! `erpctl user` and `erpctl role`: Registry's own user management (`registry access ...`)
//! run inside the running Registry container, so the command line goes through the same
//! checks and the same Keycloak client as the Workspace.

use std::process::Stdio;

use serde_json::Value;

use super::{ORGANIZATION, Stack, StackError, TENANT};

/// What to ask Registry.
#[derive(Debug, PartialEq, Eq)]
pub enum AccessCommand {
    ListUsers,
    AddUser {
        email: String,
        first_name: String,
        last_name: String,
        roles: Vec<String>,
    },
    RemoveUser {
        email: String,
    },
    ListRoles,
}

impl AccessCommand {
    /// The words after `registry` for the installation's company.
    pub(crate) fn arguments(&self) -> Vec<String> {
        let mut words: Vec<String> = match self {
            Self::ListUsers => vec!["users".into(), "list".into()],
            Self::ListRoles => vec!["roles".into(), "list".into()],
            Self::AddUser {
                email,
                first_name,
                last_name,
                roles,
            } => {
                let mut words = vec![
                    "users".into(),
                    "add".into(),
                    "--email".into(),
                    email.clone(),
                    "--first-name".into(),
                    first_name.clone(),
                    "--last-name".into(),
                    last_name.clone(),
                ];
                for role in roles {
                    words.extend(["--role".into(), role.clone()]);
                }
                words
            }
            Self::RemoveUser { email } => {
                vec![
                    "users".into(),
                    "remove".into(),
                    "--email".into(),
                    email.clone(),
                ]
            }
        };
        let mut all = vec!["access".to_owned()];
        all.append(&mut words);
        all.extend([
            "--tenant".into(),
            TENANT.into(),
            "--organization".into(),
            ORGANIZATION.into(),
        ]);
        all
    }
}

/// Registry's refusal: the problem document it printed on standard error.
pub(crate) fn refusal(stderr: &[u8]) -> Option<StackError> {
    let text = String::from_utf8_lossy(stderr);
    text.lines().rev().find_map(|line| {
        let problem: Value = serde_json::from_str(line).ok()?;
        Some(StackError::Refused(
            problem.get("detail")?.as_str()?.to_owned(),
        ))
    })
}

/// Run `command` in the Registry container of the running stack and return its answer.
pub(crate) fn run(stack: &Stack, command: &AccessCommand) -> Result<Value, StackError> {
    let selection = stack.selection()?;
    let mut compose = stack.compose(&selection);
    compose
        .args(["exec", "-T", "registry", "registry"])
        .args(command.arguments())
        .stdin(Stdio::null());
    let output = compose.output().map_err(|error| match error.kind() {
        std::io::ErrorKind::NotFound => StackError::DockerMissing,
        kind => StackError::Io(kind),
    })?;
    if !output.status.success() {
        return Err(refusal(&output.stderr).unwrap_or(StackError::RegistryUnavailable));
    }
    serde_json::from_slice(&output.stdout).map_err(|_| StackError::RegistryUnavailable)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn commands_name_the_installation_company() {
        let add = AccessCommand::AddUser {
            email: "max.muster@example.com".into(),
            first_name: "Max".into(),
            last_name: "Muster".into(),
            roles: vec!["purchasing".into(), "sales".into()],
        };
        assert_eq!(
            add.arguments(),
            [
                "access",
                "users",
                "add",
                "--email",
                "max.muster@example.com",
                "--first-name",
                "Max",
                "--last-name",
                "Muster",
                "--role",
                "purchasing",
                "--role",
                "sales",
                "--tenant",
                TENANT,
                "--organization",
                ORGANIZATION,
            ]
        );
        assert_eq!(
            AccessCommand::ListRoles.arguments()[..3],
            ["access", "roles", "list"]
        );
    }

    #[test]
    fn registry_refusals_become_their_detail() {
        let stderr = b"{\"level\":\"INFO\"}\n{\"status\":409,\"title\":\"Last user administrator\",\"detail\":\"At least one active user must keep the right to manage users and roles.\"}\n";
        assert!(matches!(
            refusal(stderr),
            Some(StackError::Refused(detail)) if detail.starts_with("At least one active user")
        ));
        assert!(refusal(b"Error: no such service\n").is_none());
    }
}
