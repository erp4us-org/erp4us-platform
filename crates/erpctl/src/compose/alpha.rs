//! Establish an installed baseline for a fresh, isolated alpha fixture.

use std::{
    collections::BTreeMap,
    io::{Read, Seek},
    path::{Path, PathBuf},
    process::{Command, Stdio},
    time::Duration,
};

use semver::Version;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use thiserror::Error;
use uuid::Uuid;

use super::{
    InstallError, LOCAL_HOST, ensure_operable, local_docker, lock_operations, put_fixed,
    read_private, run_command_with_io,
};
use crate::{
    config::{DeploymentConfig, Profile},
    release::{Channel, FixtureBaseline, FixtureState, ReleaseError, VerifiedManifest},
};

pub mod component;

const INTENT: &str = "alpha.intent.json";
const BASELINE: &str = "alpha.installed.json";
const SNAPSHOT: &str = "alpha.compose.json";
const PROJECT_LABEL: &str = "com.docker.compose.project";
const DOCUMENT_LIMIT: usize = 1024 * 1024;

#[derive(Clone, Copy)]
pub enum Action {
    Prepare,
    Attest,
}

pub struct Inputs<'a> {
    pub project: &'a str,
    pub manifest: &'a VerifiedManifest,
    pub bundle: &'a Path,
    pub operator_config: Option<&'a Path>,
    pub client_version: &'a Version,
}

#[derive(Debug, Error)]
pub enum BaselineError {
    #[error(transparent)]
    Install(#[from] InstallError),
    #[error(transparent)]
    Release(#[from] ReleaseError),
    #[error(
        "alpha fixture baseline requires an unused project and an initialized nightly development root"
    )]
    InvalidTarget,
    #[error("the prepared fixture inputs or recorded runtime identity do not match")]
    Conflict,
    #[error("the fixture project is not ready or does not match the prepared Compose model")]
    RuntimeMismatch,
    #[error("a fixture component operation is incomplete; use alpha recover-component")]
    RecoveryRequired,
    #[error("no interrupted fixture component operation was recorded")]
    NoRecovery,
    #[error("the fixture update failed; the verified previous digest was restored")]
    RolledBack,
}

#[derive(Clone, Deserialize, PartialEq, Eq, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Intent {
    schema_version: u32,
    deployment_id: Uuid,
    project: String,
    daemon_id: String,
    platform_version: Version,
    base_manifest_sha256: String,
    compose_sha256: String,
    images: BTreeMap<String, String>,
    overrides: BTreeMap<String, String>,
}

impl Intent {
    fn new(
        config: &DeploymentConfig,
        inputs: &Inputs<'_>,
        fixture: &FixtureBaseline,
    ) -> Result<Self, BaselineError> {
        Ok(Self {
            schema_version: 1,
            deployment_id: config.deployment_id(),
            project: inputs.project.to_owned(),
            daemon_id: daemon_id()?,
            platform_version: inputs.manifest.summary().platform_version.clone(),
            base_manifest_sha256: inputs.manifest.manifest_sha256().to_owned(),
            compose_sha256: hex::encode(Sha256::digest(&fixture.snapshot)),
            images: fixture.images.clone(),
            overrides: BTreeMap::new(),
        })
    }
}

#[derive(Clone, Deserialize, PartialEq, Eq, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Installed {
    baseline: Intent,
    containers: BTreeMap<String, String>,
    image_ids: BTreeMap<String, String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    override_approval: Option<OverrideApproval>,
}

#[derive(Clone, Deserialize, PartialEq, Eq, Serialize)]
#[serde(deny_unknown_fields)]
struct OverrideApproval {
    candidate_manifest_sha256: String,
    plan_sha256: String,
}

#[derive(Serialize)]
#[serde(tag = "phase", rename_all = "snake_case")]
pub enum ResultState {
    Prepared {
        baseline: Intent,
        compose_file: PathBuf,
    },
    Installed(Installed),
}

pub(super) fn ensure_absent(root: &Path) -> Result<(), InstallError> {
    if read_private(&root.join(INTENT))?.is_some() || read_private(&root.join(BASELINE))?.is_some()
    {
        return Err(InstallError::AlphaState);
    }
    Ok(())
}

pub fn baseline(
    config: &DeploymentConfig,
    root: &Path,
    inputs: Inputs<'_>,
    action: Action,
) -> Result<ResultState, BaselineError> {
    if config.profile() != Profile::Development
        || config.channel() != Channel::Nightly
        || !valid_project(inputs.project)
    {
        return Err(BaselineError::InvalidTarget);
    }
    let root = DeploymentConfig::normalize_root(root).map_err(|_| InstallError::UnsafeInput)?;
    let _lock = lock_operations(&root)?;
    component::ensure_no_recovery(&root)?;
    if let Some(path) = inputs.operator_config
        && read_private(path)?.is_none()
    {
        return Err(InstallError::UnsafeInput.into());
    }
    let fixture = inputs.manifest.fixture_baseline(
        inputs.bundle,
        inputs.client_version,
        inputs.operator_config,
    )?;
    if fixture.snapshot.len() > DOCUMENT_LIMIT {
        return Err(InstallError::UnsafeInput.into());
    }
    let snapshot = root.join(SNAPSHOT);
    let project = Project {
        root: &root,
        name: inputs.project,
        snapshot: &snapshot,
    };
    let intent = Intent::new(config, &inputs, &fixture)?;
    let existing = read_private(&root.join(INTENT))?;
    let intent_bytes = encode(&intent)?;
    if existing
        .as_ref()
        .is_some_and(|bytes| bytes != &intent_bytes)
    {
        return Err(BaselineError::Conflict);
    }
    let committed = read_private(&root.join(BASELINE))?;
    match action {
        Action::Prepare => {
            if committed.is_some() {
                return Err(BaselineError::Conflict);
            }
            if existing.is_none() {
                ensure_operable(&root)?;
                for name in ["installed.release", "install.intent", SNAPSHOT] {
                    if read_private(&root.join(name))?.is_some() {
                        return Err(BaselineError::InvalidTarget);
                    }
                }
            }
            project.ensure_empty(&fixture)?;
            put_fixed(&root, INTENT, &intent_bytes)?;
            put_fixed(&root, SNAPSHOT, &fixture.snapshot)?;
            Ok(ResultState::Prepared {
                baseline: intent,
                compose_file: snapshot,
            })
        }
        Action::Attest => {
            if existing.is_none() || read_private(&snapshot)?.as_deref() != Some(&fixture.snapshot)
            {
                return Err(BaselineError::Conflict);
            }
            let (containers, image_ids) = project.observe(&fixture)?;
            if intent.daemon_id != daemon_id()? {
                return Err(BaselineError::Conflict);
            }
            let installed = Installed {
                baseline: intent,
                containers,
                image_ids,
                override_approval: None,
            };
            let bytes = encode(&installed)?;
            if committed.is_some_and(|previous| previous != bytes) {
                return Err(BaselineError::Conflict);
            }
            put_fixed(&root, BASELINE, &bytes)?;
            Ok(ResultState::Installed(installed))
        }
    }
}

fn valid_project(name: &str) -> bool {
    let alphanumeric = |byte: u8| byte.is_ascii_lowercase() || byte.is_ascii_digit();
    name.len() <= 63
        && name.bytes().next().is_some_and(alphanumeric)
        && name.bytes().all(|byte| alphanumeric(byte) || byte == b'-')
}

fn encode(state: &impl Serialize) -> Result<Vec<u8>, InstallError> {
    let bytes = serde_json::to_vec(state).map_err(|_| InstallError::UnsafeInput)?;
    if bytes.len() > DOCUMENT_LIMIT {
        return Err(InstallError::UnsafeInput);
    }
    Ok(bytes)
}

struct Project<'a> {
    root: &'a Path,
    name: &'a str,
    snapshot: &'a Path,
}

impl Project<'_> {
    fn compose(&self) -> Command {
        let mut command = local_docker();
        command
            .args([
                "--host",
                LOCAL_HOST,
                "compose",
                "--project-name",
                self.name,
                "--project-directory",
            ])
            .arg(self.root)
            .args(["--env-file", "/dev/null", "--file"])
            .arg(self.snapshot);
        command
    }

    fn container_ids(&self) -> Result<Vec<String>, BaselineError> {
        let output = docker(&[
            "container",
            "ls",
            "--all",
            "--quiet",
            "--no-trunc",
            "--filter",
            &format!("label={PROJECT_LABEL}={}", self.name),
        ])?;
        let mut ids = output
            .lines()
            .map(|id| {
                if full_id(id) {
                    Ok(id.to_owned())
                } else {
                    Err(BaselineError::RuntimeMismatch)
                }
            })
            .collect::<Result<Vec<_>, _>>()?;
        ids.sort_unstable();
        Ok(ids)
    }

    fn ensure_empty(&self, fixture: &FixtureBaseline) -> Result<(), BaselineError> {
        if !self.container_ids()?.is_empty() {
            return Err(BaselineError::InvalidTarget);
        }
        for resource in ["volume", "network"] {
            if !docker(&[
                resource,
                "ls",
                "--quiet",
                "--filter",
                &format!("label={PROJECT_LABEL}={}", self.name),
            ])?
            .is_empty()
            {
                return Err(BaselineError::InvalidTarget);
            }
        }
        if !docker(&[
            "network",
            "ls",
            "--quiet",
            "--filter",
            &format!("name=^{}_default$", self.name),
        ])?
        .is_empty()
        {
            return Err(BaselineError::InvalidTarget);
        }
        for name in &fixture.volumes {
            let name = self.volume_name(name);
            if docker(&[
                "volume",
                "ls",
                "--format",
                "{{.Name}}",
                "--filter",
                &format!("name={name}"),
            ])?
            .lines()
            .any(|entry| entry == name)
            {
                return Err(BaselineError::InvalidTarget);
            }
        }
        Ok(())
    }

    fn volume_name(&self, name: &str) -> String {
        format!("{}_{name}", self.name)
    }

    fn model_hashes(&self) -> Result<Identities, BaselineError> {
        let mut command = self.compose();
        command.args(["config", "--hash=*"]);
        capture(command)?
            .lines()
            .map(|line| {
                line.split_once(' ')
                    .map(|(name, hash)| (name.to_owned(), hash.to_owned()))
                    .ok_or(BaselineError::RuntimeMismatch)
            })
            .collect()
    }

    fn containers(&self) -> Result<BTreeMap<String, ObservedContainer>, BaselineError> {
        let ids = self.container_ids()?;
        let mut containers = BTreeMap::new();
        for id in &ids {
            let container: Container = decode(&docker(&[
                "container",
                "inspect",
                "--format",
                CONTAINER_FIELDS,
                id,
            ])?)?;
            if container.project != self.name
                || container.directory != self.root
                || container.one_off != "False"
                || containers
                    .insert(
                        container.service.clone(),
                        ObservedContainer {
                            id: id.clone(),
                            container,
                        },
                    )
                    .is_some()
            {
                return Err(BaselineError::RuntimeMismatch);
            }
        }
        if self.container_ids()? != ids {
            return Err(BaselineError::RuntimeMismatch);
        }
        Ok(containers)
    }

    fn observe(
        &self,
        fixture: &FixtureBaseline,
    ) -> Result<(Identities, Identities), BaselineError> {
        let hashes = self.model_hashes()?;
        let containers = self.containers()?;
        if containers.len() != fixture.services.len() || hashes.len() != fixture.services.len() {
            return Err(BaselineError::RuntimeMismatch);
        }
        let image_ids = fixture
            .images
            .iter()
            .map(|(role, reference)| Ok((role.clone(), inspect_image(reference)?)))
            .collect::<Result<Identities, BaselineError>>()?;
        for volume in &fixture.volumes {
            self.check_volume(volume)?;
        }
        let containers = containers
            .into_iter()
            .map(|(name, observed)| {
                let service = fixture
                    .services
                    .get(&name)
                    .ok_or(BaselineError::RuntimeMismatch)?;
                let container = observed.container;
                if !self.matches_model(&container, &hashes)
                    || fixture.images.get(&service.role) != Some(&container.reference)
                    || image_ids.get(&service.role) != Some(&container.image_id)
                    || !container.matches_state(&service.expected_state)
                    || !self.matches_mounts(&container.mounts, &service.mounts)
                {
                    return Err(BaselineError::RuntimeMismatch);
                }
                Ok((name, observed.id))
            })
            .collect::<Result<_, _>>()?;
        Ok((containers, image_ids))
    }

    fn matches_model(&self, container: &Container, hashes: &Identities) -> bool {
        container.files == self.snapshot
            && hashes.get(&container.service) == Some(&container.config_hash)
    }

    fn matches_mounts(
        &self,
        observed: &[Mount],
        expected: &BTreeMap<String, (String, bool)>,
    ) -> bool {
        let mounts: BTreeMap<_, _> = observed
            .iter()
            .map(|mount| (mount.destination.as_str(), mount))
            .collect();
        observed.len() == expected.len()
            && expected.iter().all(|(target, (source, rw))| {
                mounts.get(target.as_str()).is_some_and(|mount| {
                    mount.kind == "volume"
                        && mount.name == self.volume_name(source)
                        && mount.rw == *rw
                })
            })
    }

    fn check_volume(&self, name: &str) -> Result<String, BaselineError> {
        let volume: Volume = decode(&docker(&[
            "volume",
            "inspect",
            "--format",
            r#"[{{json .Driver}},{{json .Scope}},{{json (index .Labels "com.docker.compose.project")}},{{json (index .Labels "com.docker.compose.volume")}},{{json .Options}},{{json .CreatedAt}}]"#,
            &self.volume_name(name),
        ])?)?;
        if volume.driver != "local"
            || volume.scope != "local"
            || volume.project != self.name
            || volume.name != name
            || volume.created_at.is_empty()
            || volume.options.is_some_and(|options| !options.is_empty())
        {
            return Err(BaselineError::RuntimeMismatch);
        }
        Ok(volume.created_at)
    }
}

type Identities = BTreeMap<String, String>;

struct ObservedContainer {
    id: String,
    container: Container,
}

#[derive(Deserialize)]
struct Volume {
    driver: String,
    scope: String,
    project: String,
    name: String,
    options: Option<BTreeMap<String, String>>,
    created_at: String,
}

const CONTAINER_FIELDS: &str = concat!(
    r#"{"service":{{json (index .Config.Labels "com.docker.compose.service")}},"#,
    r#""project":{{json (index .Config.Labels "com.docker.compose.project")}},"#,
    r#""files":{{json (index .Config.Labels "com.docker.compose.project.config_files")}},"#,
    r#""directory":{{json (index .Config.Labels "com.docker.compose.project.working_dir")}},"#,
    r#""config_hash":{{json (index .Config.Labels "com.docker.compose.config-hash")}},"#,
    r#""one_off":{{json (index .Config.Labels "com.docker.compose.oneoff")}},"#,
    r#""reference":{{json .Config.Image}},"image_id":{{json .Image}},"#,
    r#""status":{{json .State.Status}},"exit_code":{{json .State.ExitCode}},"#,
    r#""health":{{if .State.Health}}{{json .State.Health.Status}}{{else}}null{{end}},"mounts":{{json .Mounts}},"#,
    r#""networks":{{json .NetworkSettings.Networks}}}"#,
);

#[derive(Deserialize)]
struct Container {
    service: String,
    project: String,
    files: PathBuf,
    directory: PathBuf,
    config_hash: String,
    one_off: String,
    reference: String,
    image_id: String,
    status: String,
    exit_code: i32,
    health: Option<String>,
    mounts: Vec<Mount>,
    networks: BTreeMap<String, NetworkAttachment>,
}

#[derive(Deserialize)]
struct NetworkAttachment {
    #[serde(rename = "NetworkID")]
    id: String,
}

impl Container {
    fn matches_state(&self, expected: &FixtureState) -> bool {
        match expected {
            FixtureState::Running => {
                self.status == "running"
                    && self
                        .health
                        .as_deref()
                        .is_none_or(|value| value == "healthy")
            }
            FixtureState::Healthy => {
                self.status == "running" && self.health.as_deref() == Some("healthy")
            }
            FixtureState::Completed => self.status == "exited" && self.exit_code == 0,
        }
    }
}

#[derive(Deserialize)]
#[serde(rename_all = "PascalCase")]
struct Mount {
    #[serde(rename = "Type")]
    kind: String,
    #[serde(default)]
    name: String,
    destination: String,
    #[serde(rename = "RW")]
    rw: bool,
}

fn inspect_image(reference: &str) -> Result<String, BaselineError> {
    inspect_fixture_image(reference, false)
}

fn inspect_fixture_image(reference: &str, without_volumes: bool) -> Result<String, BaselineError> {
    let (id, os, arch, digests, has_volumes): (String, String, String, Vec<String>, bool) = decode(
        &docker(&[
            "image",
            "inspect",
            "--format",
            r#"[{{json .Id}},{{json .Os}},{{json .Architecture}},{{json .RepoDigests}},{{if index .Config "Volumes"}}true{{else}}false{{end}}]"#,
            reference,
        ])?,
    )?;
    // Docker reports Docker Hub RepoDigests in familiar (unqualified) form.
    let familiar = reference
        .strip_prefix("docker.io/")
        .map(|repository| repository.strip_prefix("library/").unwrap_or(repository));
    if os != "linux"
        || arch != "amd64"
        || !digests
            .iter()
            .any(|digest| digest == reference || Some(digest.as_str()) == familiar)
        || !id.strip_prefix("sha256:").is_some_and(full_id)
        || (without_volumes && has_volumes)
    {
        return Err(BaselineError::RuntimeMismatch);
    }
    Ok(id)
}

fn full_id(id: &str) -> bool {
    id.len() == 64
        && id
            .bytes()
            .all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'))
}

fn daemon_id() -> Result<String, BaselineError> {
    let (identity, os, arch): (String, String, String) = decode(&docker(&[
        "info",
        "--format",
        "[{{json .ID}},{{json .OSType}},{{json .Architecture}}]",
    ])?)?;
    if os != "linux"
        || arch != "x86_64"
        || identity.is_empty()
        || !identity.bytes().all(|byte| byte.is_ascii_graphic())
    {
        return Err(BaselineError::RuntimeMismatch);
    }
    Ok(identity)
}

fn decode<T: serde::de::DeserializeOwned>(output: &str) -> Result<T, BaselineError> {
    serde_json::from_str(output).map_err(|_| BaselineError::RuntimeMismatch)
}

fn docker(args: &[&str]) -> Result<String, BaselineError> {
    let mut command = local_docker();
    command.args(["--host", LOCAL_HOST]).args(args);
    capture(command)
}

fn capture(command: Command) -> Result<String, BaselineError> {
    let operation = "inspect alpha fixture on the local daemon";
    let mut output = tempfile::tempfile().map_err(InstallError::from)?;
    let stdout = output.try_clone().map_err(InstallError::from)?;
    match run_command_with_io(
        command,
        Duration::from_secs(15),
        Stdio::null(),
        stdout.into(),
    )
    .map_err(InstallError::from)?
    {
        Some(true) => {}
        Some(false) => return Err(InstallError::Compose(operation).into()),
        None => return Err(InstallError::Timeout(operation).into()),
    }
    output.rewind().map_err(InstallError::from)?;
    let mut bytes = Vec::new();
    output
        .take(DOCUMENT_LIMIT as u64 + 1)
        .read_to_end(&mut bytes)
        .map_err(InstallError::from)?;
    if bytes.len() > DOCUMENT_LIMIT {
        return Err(BaselineError::RuntimeMismatch);
    }
    let text = std::str::from_utf8(&bytes).map_err(|_| BaselineError::RuntimeMismatch)?;
    Ok(text.trim_end_matches('\n').to_owned())
}
