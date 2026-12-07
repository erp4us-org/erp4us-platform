use std::{
    fs,
    os::unix::fs::{FileTypeExt, MetadataExt},
    path::PathBuf,
    process::Command,
    thread::sleep,
    time::{Duration, Instant},
};

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use time::{OffsetDateTime, format_description::well_known::Rfc3339};

use super::{Agent, Binding, Reason, SERVICE, Snapshot, State};
use crate::compose::{InstallError, capture_command, full_id, local_docker, run_command};

const INSPECT_TIMEOUT: Duration = Duration::from_secs(3);
const MAX_CONTAINERS: usize = 32;
const MAX_OUTPUT: u64 = 64 * 1024;
const INSPECTION: &str = "inspect demonstrator containers";
const RESTART: &str = "restart manufacturing";

// Inspect only lifecycle metadata. Do not fetch environment, logs or health output.
const FIELDS: &str = concat!(
    r#"{"identity":{"id":{{json .Id}},"image_id":{{json .Image}},"#,
    r#""config_hash":{{json (index .Config.Labels "com.docker.compose.config-hash")}}},"#,
    r#""project":{{json (index .Config.Labels "com.docker.compose.project")}},"#,
    r#""service":{{json (index .Config.Labels "com.docker.compose.service")}},"#,
    r#""directory":{{json (index .Config.Labels "com.docker.compose.project.working_dir")}},"#,
    r#""files":{{json (index .Config.Labels "com.docker.compose.project.config_files")}},"#,
    r#""one_off":{{json (index .Config.Labels "com.docker.compose.oneoff")}},"#,
    r#""state":{{json .State.Status}},"started_at":{{json .State.StartedAt}},"#,
    r#""finished_at":{{json .State.FinishedAt}},"restart_count":{{json .RestartCount}},"#,
    r#""health":{{with index .State "Health"}}{{json .Status}}{{else}}null{{end}}}"#,
);

#[derive(Clone, PartialEq, Eq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Identity {
    id: String,
    image_id: String,
    config_hash: String,
}

#[derive(Deserialize, Serialize)]
pub(super) struct Container {
    pub(super) identity: Identity,
    project: String,
    service: String,
    directory: PathBuf,
    files: String,
    one_off: String,
    state: String,
    started_at: String,
    finished_at: String,
    restart_count: u64,
    health: Option<String>,
}

impl Container {
    pub(super) fn is_ready(&self) -> bool {
        self.state == "running" && self.health.as_deref() == Some("healthy")
    }
}

pub(super) struct Observation {
    socket: (u64, u64),
    pub(super) selected: Container,
    peers: Vec<Container>,
}

impl Observation {
    pub(super) fn snapshot(&self, agent: &Agent) -> Result<Snapshot, Reason> {
        let state = match (self.selected.state.as_str(), &self.selected.health) {
            ("running", Some(_)) => State::Running,
            ("exited", Some(_)) => State::Exited,
            _ => return Err(Reason::HostUnavailable),
        };
        let bytes = serde_json::to_vec(&(
            agent.binding_digest()?,
            agent.epoch,
            self.socket,
            &self.selected,
            &self.peers,
        ))
        .map_err(|_| Reason::HostUnavailable)?;
        let digest = Sha256::digest(bytes);
        let mut bytes = [0; 16];
        bytes.copy_from_slice(&digest[..16]);
        Ok(Snapshot {
            revision: uuid::Builder::from_custom_bytes(bytes).into_uuid(),
            state,
        })
    }
}

pub(super) struct Runtime<'a> {
    binding: &'a Binding,
}

impl<'a> Runtime<'a> {
    pub(super) fn new(binding: &'a Binding) -> Self {
        Self { binding }
    }

    fn socket(&self) -> Result<(u64, u64), InstallError> {
        let metadata = fs::symlink_metadata(&self.binding.docker_socket)?;
        if !metadata.file_type().is_socket() {
            return Err(InstallError::UnsafeInput);
        }
        Ok((metadata.dev(), metadata.ino()))
    }

    fn docker(&self) -> Command {
        let mut host = std::ffi::OsString::from("unix://");
        host.push(&self.binding.docker_socket);
        let mut command = local_docker();
        command.arg("--host").arg(host);
        command
    }

    pub(super) fn observe(&self) -> Result<Observation, InstallError> {
        let socket = self.socket()?;
        let mut command = self.docker();
        command.args([
            "container",
            "ls",
            "--all",
            "--quiet",
            "--no-trunc",
            "--filter",
            &format!("label=com.docker.compose.project={}", self.binding.project),
        ]);
        let list = capture_command(command, INSPECT_TIMEOUT, MAX_OUTPUT, INSPECTION)?;
        let mut ids: Vec<_> = list.lines().collect();
        ids.sort_unstable();
        if ids.is_empty() || ids.len() > MAX_CONTAINERS || !ids.iter().all(|id| full_id(id)) {
            return Err(InstallError::UnsafeInput);
        }
        let containers = self.inspect(&ids)?;
        let mut selected = None;
        let mut peers = Vec::new();
        for container in containers {
            if container.service == SERVICE {
                if selected.replace(container).is_some() {
                    return Err(InstallError::UnsafeInput);
                }
            } else {
                peers.push(container);
            }
        }
        if socket != self.socket()? {
            return Err(InstallError::UnsafeInput);
        }
        Ok(Observation {
            socket,
            selected: selected.ok_or(InstallError::UnsafeInput)?,
            peers,
        })
    }

    fn inspect(&self, ids: &[&str]) -> Result<Vec<Container>, InstallError> {
        let mut command = self.docker();
        command
            .args(["container", "inspect", "--format", FIELDS])
            .args(ids);
        let output = capture_command(command, INSPECT_TIMEOUT, MAX_OUTPUT, INSPECTION)?;
        let lines: Vec<_> = output.lines().collect();
        if lines.len() != ids.len() {
            return Err(InstallError::UnsafeInput);
        }
        lines
            .into_iter()
            .zip(ids)
            .map(|(line, id)| {
                let container: Container =
                    serde_json::from_str(line).map_err(|_| InstallError::UnsafeInput)?;
                if container.identity.id != *id
                    || !container
                        .identity
                        .image_id
                        .strip_prefix("sha256:")
                        .is_some_and(full_id)
                    || !full_id(&container.identity.config_hash)
                    || container.project != self.binding.project
                    || container.directory != self.binding.working_directory
                    || container.files.is_empty()
                    || !container.one_off.eq_ignore_ascii_case("false")
                {
                    return Err(InstallError::UnsafeInput);
                }
                Ok(container)
            })
            .collect()
    }

    pub(super) fn restart(&self, observation: &Observation) -> Result<(), InstallError> {
        let before = &observation.selected;
        if self.socket()? != observation.socket {
            return Err(InstallError::UnsafeInput);
        }
        let started_at = parse_time(&before.started_at)?;
        let mut command = self.docker();
        let id = before.identity.id.as_str();
        command.args(["container", "restart", "--time", "5", id]);
        match run_command(command, Duration::from_secs(10))? {
            Some(true) => {}
            Some(false) => return Err(InstallError::Compose(RESTART)),
            None => return Err(InstallError::Timeout(RESTART)),
        }
        let deadline = Instant::now() + Duration::from_secs(12);
        loop {
            let mut observed = self.inspect(&[id])?;
            let after = observed.pop().ok_or(InstallError::UnsafeInput)?;
            if self.socket()? != observation.socket
                || after.identity != before.identity
                || after.service != SERVICE
            {
                return Err(InstallError::UnsafeInput);
            }
            if parse_time(&after.started_at)? > started_at && after.is_ready() {
                return Ok(());
            }
            if Instant::now() >= deadline {
                return Err(InstallError::Timeout("verify manufacturing recovery"));
            }
            sleep(Duration::from_millis(250));
        }
    }
}

fn parse_time(value: &str) -> Result<OffsetDateTime, InstallError> {
    OffsetDateTime::parse(value, &Rfc3339).map_err(|_| InstallError::UnsafeInput)
}
