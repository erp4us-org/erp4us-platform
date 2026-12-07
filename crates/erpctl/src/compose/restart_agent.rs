//! Linux-only host side of the Diagnostics manufacturing restart contract.

mod runtime;

use std::{
    collections::BTreeMap,
    fs::{self, File, Permissions},
    io::Read,
    os::unix::{
        fs::{MetadataExt, PermissionsExt},
        net::{UnixListener, UnixStream},
    },
    path::{Path, PathBuf},
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use uuid::Uuid;

use super::{InstallError, lock_operations, read_private, update::persist_state, valid_project};
use crate::config::{DeploymentConfig, Profile};
use runtime::{Identity, Runtime};

const CONFIG: &str = "restart-agent.json";
const JOURNAL: &str = "restart-receipts-v1.json";
const MAX_RECEIPTS: usize = 512;
const MAX_REQUEST: usize = 1024;
const PREVIEW_MS: u64 = 60_000;
const RETENTION_MS: u64 = 300_000;
const SERVICE: &str = "manufacturing";

#[derive(Clone, PartialEq, Eq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Binding {
    project: String,
    working_directory: PathBuf,
    docker_socket: PathBuf,
    diagnostics_uid: u32,
    actor_id: Uuid,
}

#[derive(Clone, Copy, PartialEq, Eq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Target {
    deployment_id: Uuid,
    service_id: Service,
}

#[derive(Clone, Copy, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
enum Service {
    Manufacturing,
}

#[derive(Clone, Copy, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
enum State {
    Running,
    Exited,
}

#[derive(Clone, Copy, PartialEq, Eq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Snapshot {
    revision: Uuid,
    state: State,
}

#[derive(Clone, Copy, PartialEq, Eq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Preview {
    preview_id: Uuid,
    target: Target,
    snapshot: Snapshot,
    expires_at_unix_ms: u64,
}

#[derive(Clone, Copy, PartialEq, Eq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Dispatch {
    actor_id: Uuid,
    preview: Preview,
    confirm_restart: bool,
}

#[derive(Deserialize)]
#[serde(tag = "operation", rename_all = "snake_case", deny_unknown_fields)]
enum Request {
    Snapshot { target: Target },
    Execute { dispatch: Dispatch },
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
enum Reason {
    InvalidRequest,
    ConfirmationRequired,
    TargetDenied,
    PreviewGone,
    StateChanged,
    HostUnavailable,
    RecoveryRequired,
    RestartVerified,
}

impl Reason {
    fn reply(self) -> Reply {
        let state = match self {
            Self::RestartVerified => "restarted",
            Self::RecoveryRequired => "recovery_required",
            _ => "not_started",
        };
        Reply::Progress {
            state,
            reason: self,
        }
    }
}

#[derive(Serialize)]
#[serde(untagged)]
enum Reply {
    Snapshot(Snapshot),
    Progress { state: &'static str, reason: Reason },
}

#[derive(Default, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Journal {
    receipts: BTreeMap<Uuid, Receipt>,
    blocked: Option<Pending>,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Receipt {
    dispatch: Dispatch,
    reason: Reason,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Pending {
    operation_id: Uuid,
    binding: String,
    identity: Identity,
}

impl Journal {
    fn load(root: &Path) -> Result<Self, InstallError> {
        read_private(&root.join(JOURNAL))?
            .map(|bytes| serde_json::from_slice(&bytes).map_err(|_| InstallError::UnsafeInput))
            .transpose()
            .map(Option::unwrap_or_default)
    }

    fn save(&self, root: &Path) -> Result<(), InstallError> {
        persist_state(root, JOURNAL, self)
    }
}

struct Agent {
    root: PathBuf,
    deployment_id: Uuid,
    binding: Binding,
    epoch: Uuid,
}

impl Agent {
    fn load(root: &Path) -> Result<Self, InstallError> {
        let root = DeploymentConfig::normalize_root(root).map_err(|_| InstallError::UnsafeInput)?;
        let deployment = DeploymentConfig::load(&root).map_err(|_| InstallError::UnsafeInput)?;
        if deployment.profile() != Profile::Demo {
            return Err(InstallError::UnsupportedProfile);
        }
        let bytes = read_private(&root.join(CONFIG))?.ok_or(InstallError::UnsafeInput)?;
        let binding: Binding =
            serde_json::from_slice(&bytes).map_err(|_| InstallError::UnsafeInput)?;
        if binding.actor_id.is_nil()
            || binding.diagnostics_uid == 0
            || !valid_project(&binding.project)
            || !binding.working_directory.is_absolute()
            || !binding.docker_socket.is_absolute()
        {
            return Err(InstallError::UnsafeInput);
        }
        Ok(Self {
            root,
            deployment_id: deployment.deployment_id(),
            binding,
            epoch: Uuid::new_v4(),
        })
    }

    fn lock(&self) -> Result<File, InstallError> {
        let lock = lock_operations(&self.root)?;
        let current = Self::load(&self.root)?;
        if current.deployment_id != self.deployment_id || current.binding != self.binding {
            return Err(InstallError::UnsafeInput);
        }
        super::ensure_no_restore(&self.root)?;
        if super::update::pending(&self.root)? {
            return Err(InstallError::UpdateIncomplete);
        }
        Ok(lock)
    }

    fn handle(&self, request: Request) -> Result<Reply, Reason> {
        let target = match request {
            Request::Snapshot { target } => target,
            Request::Execute { dispatch } => {
                if dispatch.actor_id != self.binding.actor_id {
                    return Err(Reason::TargetDenied);
                }
                if !dispatch.confirm_restart {
                    return Err(Reason::ConfirmationRequired);
                }
                if dispatch.preview.preview_id.is_nil()
                    || dispatch.preview.snapshot.revision.is_nil()
                {
                    return Err(Reason::InvalidRequest);
                }
                dispatch.preview.target
            }
        };
        if target.deployment_id != self.deployment_id {
            return Err(Reason::TargetDenied);
        }

        let _lock = self.lock().map_err(|_| Reason::HostUnavailable)?;
        let mut journal = Journal::load(&self.root).map_err(|_| Reason::RecoveryRequired)?;
        let runtime = Runtime::new(&self.binding);
        match request {
            Request::Snapshot { .. } => {
                if journal.blocked.is_some() {
                    return Err(Reason::RecoveryRequired);
                }
                let observation = runtime.observe().map_err(|_| Reason::HostUnavailable)?;
                Ok(Reply::Snapshot(observation.snapshot(self)?))
            }
            Request::Execute { dispatch } => {
                Ok(self.execute(&runtime, &mut journal, dispatch)?.reply())
            }
        }
    }

    fn execute(
        &self,
        runtime: &Runtime<'_>,
        journal: &mut Journal,
        dispatch: Dispatch,
    ) -> Result<Reason, Reason> {
        let preview = dispatch.preview;
        let operation_id = preview.preview_id;
        let now = unix_ms()?;
        if let Some(receipt) = journal.receipts.get(&operation_id) {
            return if receipt.dispatch == dispatch
                && now
                    < preview
                        .expires_at_unix_ms
                        .saturating_add(RETENTION_MS - PREVIEW_MS)
            {
                Ok(receipt.reason)
            } else {
                Err(Reason::PreviewGone)
            };
        }
        if !valid_at(preview, now) {
            return Err(Reason::PreviewGone);
        }
        if journal.blocked.is_some() {
            return Err(Reason::RecoveryRequired);
        }
        if journal.receipts.len() >= MAX_RECEIPTS {
            return Err(Reason::HostUnavailable);
        }

        // Consume an accepted operation ID even when preflight rejects it.
        let observation = runtime
            .observe()
            .map_err(|_| Reason::HostUnavailable)
            .and_then(|observation| {
                if observation.snapshot(self)? == preview.snapshot {
                    Ok(observation)
                } else {
                    Err(Reason::StateChanged)
                }
            });
        let reason = match &observation {
            Ok(_) => Reason::RecoveryRequired,
            Err(reason) => *reason,
        };
        journal
            .receipts
            .insert(operation_id, Receipt { dispatch, reason });
        if let Ok(observation) = &observation {
            journal.blocked = Some(Pending {
                operation_id,
                binding: self.binding_digest()?,
                identity: observation.selected.identity.clone(),
            });
        }
        journal
            .save(&self.root)
            .map_err(|_| Reason::HostUnavailable)?;
        let Ok(observation) = observation else {
            return Ok(reason);
        };

        let reason = if !valid_at(preview, unix_ms()?) {
            Reason::PreviewGone
        } else if runtime.restart(&observation).is_ok() {
            Reason::RestartVerified
        } else {
            return Ok(Reason::RecoveryRequired);
        };
        journal.blocked = None;
        journal
            .receipts
            .insert(operation_id, Receipt { dispatch, reason });
        journal
            .save(&self.root)
            .map_err(|_| Reason::RecoveryRequired)?;
        Ok(reason)
    }

    fn binding_digest(&self) -> Result<String, Reason> {
        serde_json::to_vec(&(self.deployment_id, &self.binding))
            .map(|bytes| hex::encode(Sha256::digest(bytes)))
            .map_err(|_| Reason::HostUnavailable)
    }
}

fn unix_ms() -> Result<u64, Reason> {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .ok()
        .and_then(|duration| u64::try_from(duration.as_millis()).ok())
        .ok_or(Reason::HostUnavailable)
}

fn valid_at(preview: Preview, now: u64) -> bool {
    (1..=PREVIEW_MS).contains(&preview.expires_at_unix_ms.saturating_sub(now))
}

/// Reconcile a blocked dispatch without executing it again or changing its receipt.
pub fn recover(root: &Path, operation_id: Uuid) -> Result<(), InstallError> {
    let agent = Agent::load(root)?;
    let _lock = agent.lock()?;
    let mut journal = Journal::load(&agent.root)?;
    let pending = journal.blocked.as_ref().ok_or(InstallError::UnsafeInput)?;
    if pending.operation_id != operation_id
        || Some(&pending.binding) != agent.binding_digest().ok().as_ref()
    {
        return Err(InstallError::UnsafeInput);
    }
    let observed = Runtime::new(&agent.binding).observe()?;
    if observed.selected.identity != pending.identity || !observed.selected.is_ready() {
        return Err(InstallError::Compose("verify manufacturing recovery"));
    }
    journal.blocked = None;
    journal.save(&agent.root)
}

/// Serve one bounded request per authenticated local connection.
pub fn serve(root: &Path, socket: &Path) -> Result<(), InstallError> {
    let agent = Agent::load(root)?;
    let directory = socket.parent().ok_or(InstallError::UnsafeInput)?;
    if !socket.is_absolute() || directory.canonicalize()? != directory {
        return Err(InstallError::UnsafeInput);
    }
    let metadata = directory.metadata()?;
    if metadata.uid() != rustix::process::geteuid().as_raw() || metadata.mode() & 0o022 != 0 {
        return Err(InstallError::UnsafeInput);
    }
    let listener = UnixListener::bind(socket)?;
    fs::set_permissions(socket, Permissions::from_mode(0o660))?;
    for connection in listener.incoming() {
        let mut stream = connection?;
        if rustix::net::sockopt::socket_peercred(&stream)
            .is_ok_and(|peer| peer.uid.as_raw() == agent.binding.diagnostics_uid)
        {
            let reply = read_request(&mut stream)
                .and_then(|request| agent.handle(request))
                .unwrap_or_else(Reason::reply);
            // A disconnected client cannot cancel a committed lifecycle operation.
            if stream
                .set_write_timeout(Some(Duration::from_secs(1)))
                .is_ok()
            {
                let _ = serde_json::to_writer(stream, &reply);
            }
        }
    }
    Ok(())
}

fn read_request(stream: &mut UnixStream) -> Result<Request, Reason> {
    let deadline = Instant::now() + Duration::from_secs(2);
    let mut bytes = Vec::new();
    let mut chunk = [0; MAX_REQUEST + 1];
    loop {
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return Err(Reason::InvalidRequest);
        }
        stream
            .set_read_timeout(Some(remaining))
            .map_err(|_| Reason::InvalidRequest)?;
        let size = stream
            .read(&mut chunk)
            .map_err(|_| Reason::InvalidRequest)?;
        if size == 0 {
            return serde_json::from_slice(&bytes).map_err(|_| Reason::InvalidRequest);
        }
        if bytes.len() + size > MAX_REQUEST {
            return Err(Reason::InvalidRequest);
        }
        bytes.extend_from_slice(&chunk[..size]);
    }
}
