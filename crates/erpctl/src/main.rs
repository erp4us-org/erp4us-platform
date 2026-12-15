use std::{ffi::OsString, io, net::IpAddr, path::PathBuf, process::ExitCode};

use clap::{Parser, Subcommand, ValueEnum};
use erpctl::backup::{self, BackupError};
use erpctl::config::{Channel, ConfigError, DeploymentConfig, Profile};
use erpctl::docker::{self, ProbeError};
use erpctl::stack::{self, AccessCommand, InitOptions, StackError, StackProfile, UpOptions};
use serde::Serialize;

const VERSION: &str = env!("CARGO_PKG_VERSION");

#[derive(Parser)]
#[command(
    version,
    about = "Install and run erp4us with the images pinned in images.lock"
)]
struct Cli {
    #[arg(long, global = true, value_enum, default_value_t = Output::Text)]
    output: Output,

    /// Operator-owned private deployment directory (its parent must exist).
    #[arg(long, global = true, default_value = ".erp4us")]
    root: PathBuf,

    /// erp4us-platform directory with compose.yaml and images.lock.
    #[arg(long, global = true, default_value = ".")]
    platform_dir: PathBuf,

    #[command(subcommand)]
    command: Command,
}

#[derive(Clone, Copy, PartialEq, Eq, ValueEnum)]
enum Output {
    Text,
    Json,
}

#[derive(Subcommand)]
enum Command {
    /// Initialize the deployment and generate every secret and certificate of the stack.
    Init {
        #[arg(long)]
        dry_run: bool,
        /// Host name users open over HTTPS [default: erp4us.localhost].
        #[arg(long)]
        host: Option<String>,
        /// HTTPS port of the host [default: 443].
        #[arg(long, value_parser = clap::value_parser!(u16).range(1..))]
        port: Option<u16>,
        /// Address the HTTPS port binds to [default: 127.0.0.1].
        #[arg(long)]
        listen: Option<IpAddr>,
    },
    /// Start the stack (core plus selected profiles) and wait until it is healthy.
    Up {
        /// Business profiles to add to the core; repeat or use `all`.
        #[arg(long = "profile", value_enum)]
        profiles: Vec<StackProfile>,
        /// Development only: build the Backend images from this erp4us checkout.
        #[arg(long)]
        build_from: Option<PathBuf>,
        /// Development only: build the Workspace UI image from this erp4us-ui checkout.
        #[arg(long)]
        ui_from: Option<PathBuf>,
        /// Seconds to wait for health after starting the containers.
        #[arg(long, default_value_t = 600)]
        wait_timeout: u64,
        /// Publish the Keycloak administration console on the listen address. Without it, the
        /// console is reachable only on 127.0.0.1 (for example through an SSH tunnel).
        /// `update` keeps the choice of the last `up`.
        #[arg(long)]
        expose_keycloak_admin: bool,
    },
    /// Bring the installation to this platform checkout: add new generated settings, give
    /// the administrator the release's permissions, pull images.lock and recreate the
    /// remembered profiles.
    Update {
        /// Seconds to wait for health after starting the containers.
        #[arg(long, default_value_t = 600)]
        wait_timeout: u64,
    },
    /// Back up the whole installation, check a backup, or restore one into an empty deployment.
    Backup {
        #[command(subcommand)]
        command: BackupCommand,
    },
    /// Serve the admin panel's restarts, updates and rollbacks of single services:
    /// Diagnostics reaches this agent on a socket in the stack directory. Runs until stopped.
    Agent,
    /// Stop and remove the stack's containers; data stays unless --volumes.
    Down {
        /// Also delete every database, document and key store. Cannot be undone.
        #[arg(long)]
        volumes: bool,
    },
    /// Run a docker compose subcommand on the stack, e.g. `erpctl compose -- logs keycloak`.
    Compose {
        #[arg(trailing_var_arg = true, allow_hyphen_values = true, required = true)]
        args: Vec<OsString>,
    },
    /// Add, remove and list the people who sign in (the same as Administration → Users).
    User {
        #[command(subcommand)]
        command: UserCommand,
    },
    /// List the roles and their permissions (change them in Administration → Roles).
    Role {
        #[command(subcommand)]
        command: RoleCommand,
    },
    /// Inspect local deployment configuration, never secrets.
    Config {
        #[command(subcommand)]
        command: ConfigCommand,
    },
    /// Check local configuration, Compose and Docker access without changing services.
    Doctor,
    /// Print the erpctl version.
    Version,
}

#[derive(Subcommand)]
enum BackupCommand {
    /// Stop the stack briefly and archive its settings, secrets and every volume.
    Create,
    /// Check a backup's files against their recorded SHA-256 without Docker.
    Verify { bundle: PathBuf },
    /// Restore a verified backup into an empty deployment of the same images.lock.
    Restore { bundle: PathBuf },
}

#[derive(Subcommand)]
enum UserCommand {
    /// Create a Keycloak account with a first password (shown once) and give it roles.
    Add {
        #[arg(long)]
        email: String,
        #[arg(long)]
        first_name: String,
        #[arg(long)]
        last_name: String,
        /// Role ID, e.g. administrator, sales, purchasing, warehouse; repeat for more.
        #[arg(long = "role")]
        roles: Vec<String>,
    },
    /// Delete the account and its roles. The last user administrator stays.
    Remove {
        #[arg(long)]
        email: String,
    },
    /// List every person with roles, status and last sign-in.
    List,
}

#[derive(Subcommand)]
enum RoleCommand {
    /// List the roles: predefined, changed and the company's own.
    List,
}

#[derive(Subcommand)]
enum ConfigCommand {
    /// Validate the local deployment configuration.
    Validate,
    /// Show the deployment identity, profile and channel.
    Show,
}

#[derive(Debug, thiserror::Error)]
enum CliError {
    #[error(transparent)]
    Config(#[from] ConfigError),
    #[error(transparent)]
    Probe(#[from] ProbeError),
    #[error(transparent)]
    Stack(#[from] StackError),
    #[error(transparent)]
    Backup(BackupError),
    #[error("docker compose exited with status {0}")]
    Passthrough(i32),
    #[error("cannot write command output")]
    Output,
}

impl From<BackupError> for CliError {
    fn from(error: BackupError) -> Self {
        match error {
            BackupError::Stack(error) => Self::Stack(error),
            BackupError::Config(error) => Self::Config(error),
            error => Self::Backup(error),
        }
    }
}

impl CliError {
    fn kind(&self) -> (&'static str, u8) {
        match self {
            Self::Config(ConfigError::NotInitialized) => ("not_initialized", 7),
            Self::Config(ConfigError::Conflict) => ("deployment_conflict", 8),
            Self::Config(ConfigError::Io(_)) => ("config_io", 3),
            Self::Config(ConfigError::Serialize) => ("internal", 1),
            Self::Config(_) => ("invalid_config", 6),
            Self::Probe(ProbeError::DockerMissing) => ("docker_missing", 9),
            Self::Probe(ProbeError::ComposeUnavailable) => ("compose_unavailable", 9),
            Self::Probe(ProbeError::DaemonUnavailable) => ("docker_daemon_unavailable", 9),
            Self::Probe(ProbeError::Timeout) => ("docker_timeout", 9),
            Self::Probe(ProbeError::Io(_)) => ("docker_io", 9),
            Self::Stack(
                StackError::InvalidHost
                | StackError::UnsupportedPath
                | StackError::InvalidLock(_)
                | StackError::InvalidCheckout(..)
                | StackError::MissingPlatformFile(_),
            ) => ("invalid_stack_input", 6),
            Self::Stack(StackError::NotInitialized) => ("not_initialized", 7),
            Self::Stack(StackError::Conflict(_) | StackError::LegacyInstall) => {
                ("deployment_conflict", 8)
            }
            Self::Stack(StackError::UnsafeState) => ("invalid_config", 6),
            Self::Stack(StackError::Unpublished(_)) => ("images_unpublished", 5),
            Self::Stack(StackError::Io(_)) => ("stack_io", 3),
            Self::Stack(StackError::DockerMissing) => ("docker_missing", 9),
            Self::Stack(StackError::Compose(_) | StackError::Timeout(_)) => ("compose_failed", 9),
            Self::Stack(StackError::Refused(_)) => ("access_refused", 10),
            Self::Stack(StackError::RegistryUnavailable) => ("registry_unavailable", 9),
            Self::Stack(_) => ("internal", 1),
            Self::Passthrough(_) => ("compose_failed", 9),
            Self::Backup(BackupError::Integrity(_)) => ("backup_integrity", 4),
            Self::Backup(BackupError::DifferentRelease) => ("backup_release_mismatch", 5),
            Self::Backup(BackupError::TargetNotEmpty(_)) => ("restore_target_not_empty", 8),
            Self::Backup(BackupError::Io(_)) => ("backup_io", 3),
            Self::Backup(_) => ("backup_failed", 9),
            Self::Output => ("internal", 1),
        }
    }
}

fn main() -> ExitCode {
    let cli = Cli::parse();
    match run(cli.command, cli.output, &cli.root, &cli.platform_dir) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            let (code, status) = error.kind();
            let message = error.to_string();
            if cli.output == Output::Json {
                eprintln!("{}", serde_json::json!({"code": code, "message": message}));
            } else {
                eprintln!("erpctl: {message}");
            }
            ExitCode::from(status)
        }
    }
}

fn run(
    command: Command,
    output: Output,
    root: &std::path::Path,
    platform: &std::path::Path,
) -> Result<(), CliError> {
    match command {
        Command::Up {
            profiles,
            build_from,
            ui_from,
            wait_timeout,
            expose_keycloak_admin,
        } => {
            let result = stack::up(
                root,
                platform,
                &UpOptions {
                    profiles,
                    backend: build_from,
                    ui: ui_from,
                    wait_timeout,
                    expose_keycloak_admin,
                },
            )?;
            write_result(
                output,
                &result,
                format_args!(
                    "erp4us is running at {}\nSign in as {}; the first-login password is in {} \
                     (Keycloak asks you to replace it).\nTo avoid browser warnings, trust {}.\n{}",
                    result.url,
                    result.admin_user,
                    result.admin_password_file.display(),
                    result.ca_certificate.display(),
                    endpoints(&result.admin_endpoints),
                ),
            )
        }
        Command::Update { wait_timeout } => {
            let result = stack::update(root, platform, wait_timeout)?;
            write_result(
                output,
                &result,
                format_args!(
                    "erp4us is updated and running at {}\nNew settings: {}\nAdministrator permissions {}\nChanged images: {}\n{}",
                    result.up.url,
                    list(result.added_settings.iter()),
                    if result.administrator_permissions_updated {
                        "updated"
                    } else {
                        "unchanged"
                    },
                    list(result.changed_images.iter()),
                    endpoints(&result.up.admin_endpoints),
                ),
            )
        }
        Command::Backup { command } => match command {
            BackupCommand::Create => {
                let result = backup::create(root, platform)?;
                write_result(
                    output,
                    &result,
                    format_args!(
                        "Backup written to {}\nVolumes: {}",
                        result.bundle.display(),
                        list(result.volumes.iter())
                    ),
                )
            }
            BackupCommand::Verify { bundle } => {
                let manifest = backup::verify(&bundle)?;
                write_result(
                    output,
                    &serde_json::json!({"valid": true, "created_at": manifest.created_at,
                                        "volumes": manifest.volumes.keys().collect::<Vec<_>>()}),
                    format_args!(
                        "Backup from {} is complete and unchanged",
                        manifest.created_at
                    ),
                )
            }
            BackupCommand::Restore { bundle } => {
                let result = backup::restore(root, platform, &bundle)?;
                write_result(
                    output,
                    &result,
                    format_args!(
                        "Restored {} and started erp4us at {}",
                        list(result.volumes.iter()),
                        result.up.url
                    ),
                )
            }
        },
        Command::Agent => {
            #[cfg(unix)]
            {
                erpctl::agent::serve(root, platform, erpctl::agent::DIAGNOSTICS_UID)?;
            }
            Ok(())
        }
        Command::Down { volumes } => {
            stack::down(root, platform, volumes)?;
            write_result(
                output,
                &serde_json::json!({"state": "down", "volumes_deleted": volumes}),
                format_args!(
                    "Stack stopped{}",
                    if volumes {
                        " and its data deleted"
                    } else {
                        "; data kept"
                    }
                ),
            )
        }
        Command::Compose { args } => {
            let status = stack::passthrough(root, platform, &args)?;
            match status.code() {
                Some(0) => Ok(()),
                code => Err(CliError::Passthrough(code.unwrap_or(-1))),
            }
        }
        Command::Init {
            dry_run,
            host,
            port,
            listen,
        } => {
            if host.as_deref().is_some_and(|host| !stack::valid_host(host)) {
                return Err(StackError::InvalidHost.into());
            }
            let result =
                DeploymentConfig::init(root, Profile::Production, Channel::Stable, dry_run)?;
            let summary = format!(
                "{} ({}, {})",
                result.action.description(),
                result.profile.as_str(),
                result.channel.as_str(),
            );
            if dry_run {
                return write_result(output, &result, format_args!("{summary}"));
            }
            let stack = stack::init(root, &InitOptions { host, port, listen })?;
            write_result(
                output,
                &serde_json::json!({
                    "action": result.action,
                    "profile": result.profile,
                    "channel": result.channel,
                    "deployment_id": result.deployment_id,
                    "stack": &stack,
                }),
                format_args!(
                    "{summary}\nStack secrets and certificates {} in {}\nNext: erpctl up, then open {}",
                    stack.action,
                    stack.directory.display(),
                    stack.url,
                ),
            )
        }
        Command::User { command } => {
            let (command, verb) = match command {
                UserCommand::Add {
                    email,
                    first_name,
                    last_name,
                    roles,
                } => (
                    AccessCommand::AddUser {
                        email,
                        first_name,
                        last_name,
                        roles,
                    },
                    "add",
                ),
                UserCommand::Remove { email } => (AccessCommand::RemoveUser { email }, "remove"),
                UserCommand::List => (AccessCommand::ListUsers, "list"),
            };
            let answer = stack::access(root, platform, &command)?;
            let text = match verb {
                "add" => added_user(&answer),
                "remove" => format!("Removed user {}", answer["removed"].as_str().unwrap_or("")),
                _ => user_table(&answer),
            };
            write_result(output, &answer, format_args!("{text}"))
        }
        Command::Role {
            command: RoleCommand::List,
        } => {
            let answer = stack::access(root, platform, &AccessCommand::ListRoles)?;
            write_result(output, &answer, format_args!("{}", role_table(&answer)))
        }
        Command::Config { command } => {
            let config = DeploymentConfig::load(root)?;
            match command {
                ConfigCommand::Validate => write_result(
                    output,
                    &serde_json::json!({"valid": true}),
                    format_args!("Deployment configuration is valid"),
                ),
                ConfigCommand::Show => write_result(
                    output,
                    &serde_json::json!({
                        "deployment_id": config.deployment_id(),
                        "profile": config.profile(),
                        "channel": config.channel(),
                    }),
                    format_args!(
                        "Deployment {} ({}, {})",
                        config.deployment_id(),
                        config.profile().as_str(),
                        config.channel().as_str(),
                    ),
                ),
            }
        }
        Command::Version => write_result(
            output,
            &serde_json::json!({"version": VERSION}),
            format_args!("erpctl {VERSION}"),
        ),
        Command::Doctor => {
            DeploymentConfig::load(root)?;
            docker::probe_local()?;
            write_result(
                output,
                &serde_json::json!({"config": "valid", "compose": "available", "local_docker": "reachable"}),
                format_args!("Deployment configuration, Compose and local Docker access are ready"),
            )
        }
    }
}

/// One line per administration endpoint: where it is and who can reach it.
fn endpoints(endpoints: &[stack::AdminEndpoint]) -> String {
    endpoints
        .iter()
        .map(|endpoint| {
            if endpoint.exposed {
                format!(
                    "{}: {} (EXPOSED on {}; run erpctl up without --expose-keycloak-admin to restrict it to loopback)",
                    endpoint.name, endpoint.url, endpoint.listen
                )
            } else {
                format!(
                    "{}: {} (loopback only; from another machine use an SSH tunnel to port {})",
                    endpoint.name,
                    endpoint.url,
                    stack::KEYCLOAK_ADMIN_PORT
                )
            }
        })
        .collect::<Vec<_>>()
        .join("\n")
}

fn text(value: &serde_json::Value) -> &str {
    value.as_str().unwrap_or("-")
}

fn roles_of(value: &serde_json::Value) -> String {
    let roles: Vec<&str> = value
        .as_array()
        .map(|roles| roles.iter().filter_map(|role| role.as_str()).collect())
        .unwrap_or_default();
    if roles.is_empty() {
        "no roles".to_owned()
    } else {
        roles.join(", ")
    }
}

fn added_user(answer: &serde_json::Value) -> String {
    let user = &answer["user"];
    format!(
        "Added {} ({} {}) with {}.\nFirst password (shown only now; Keycloak asks for a new one at the first sign-in): {}\nTakes effect within {} seconds.",
        text(&user["username"]),
        text(&user["first_name"]),
        text(&user["last_name"]),
        roles_of(&user["roles"]),
        text(&answer["first_password"]),
        answer["takes_effect_within_seconds"],
    )
}

fn user_table(answer: &serde_json::Value) -> String {
    let users = answer["users"].as_array().cloned().unwrap_or_default();
    if users.is_empty() {
        return "No users".to_owned();
    }
    users
        .iter()
        .map(|user| {
            format!(
                "{}  {} {}  [{}]  {}  last sign-in: {}",
                text(&user["username"]),
                text(&user["first_name"]),
                text(&user["last_name"]),
                roles_of(&user["roles"]),
                if user["enabled"].as_bool() == Some(true) {
                    "enabled"
                } else {
                    "disabled"
                },
                text(&user["last_sign_in"]),
            )
        })
        .collect::<Vec<_>>()
        .join("\n")
}

fn role_table(answer: &serde_json::Value) -> String {
    let roles = answer["roles"].as_array().cloned().unwrap_or_default();
    roles
        .iter()
        .map(|role| {
            let kind = match (role["predefined"].as_bool(), role["modified"].as_bool()) {
                (Some(true), Some(true)) => "predefined, changed",
                (Some(true), _) => "predefined",
                _ => "own",
            };
            let count = |key: &str| role[key].as_array().map_or(0, Vec::len);
            let new = match count("new_permissions") {
                0 => String::new(),
                n => format!(", {n} new in this release"),
            };
            format!(
                "{}  {} ({kind})  {} permissions{new}",
                text(&role["id"]),
                text(&role["name"]),
                count("permissions"),
            )
        })
        .collect::<Vec<_>>()
        .join("\n")
}

fn list<T: std::fmt::Display>(items: impl Iterator<Item = T>) -> String {
    let items: Vec<String> = items.map(|item| item.to_string()).collect();
    if items.is_empty() {
        "none".to_owned()
    } else {
        items.join(", ")
    }
}

fn write_result(
    output: Output,
    json: &impl Serialize,
    text: std::fmt::Arguments<'_>,
) -> Result<(), CliError> {
    use std::io::Write;
    let mut stdout = io::stdout().lock();
    match output {
        Output::Text => writeln!(stdout, "{text}").map_err(|_| CliError::Output),
        Output::Json => {
            serde_json::to_writer(&mut stdout, json).map_err(|_| CliError::Output)?;
            writeln!(stdout).map_err(|_| CliError::Output)
        }
    }
}
