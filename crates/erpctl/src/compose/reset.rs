//! Read-only preflight for a separately provisioned, single-store demo fixture.

use std::{path::Path, time::Duration};

use semver::Version;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use thiserror::Error;
use time::{OffsetDateTime, format_description::well_known::Rfc3339};
use uuid::Uuid;

use super::{
    InstallError, LOCAL_HOST, alpha, capture_command, full_id, local_docker, lock_operations,
    read_private, valid_project,
};
use crate::{
    config::{DeploymentConfig, Profile},
    release::{Architecture, Channel, Migration, PlannedChange, ReleaseError, VerifiedManifest},
};

const REGISTRATION: &str = "demo-reset.json";
const MODEL: &str = "demo-reset.compose.json";
const SERVICE: &str = "demo-store";

#[derive(Debug, Error)]
pub enum ResetError {
    #[error("reset requires the exact independently registered nightly demo deployment")]
    Target,
    #[error("reset registration or fixed synthetic Compose model is missing or invalid")]
    Registration,
    #[error("effective release or proposed update does not match the supported synthetic demo")]
    ReleaseState,
    #[error("local daemon, container or exclusive volume ownership could not be verified")]
    Evidence,
    #[error("the current demo reset plan differs from the expected plan SHA-256")]
    Stale,
    #[error(transparent)]
    Install(#[from] InstallError),
    #[error(transparent)]
    Release(#[from] ReleaseError),
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Registration {
    schema_version: u32,
    deployment_id: Uuid,
    profile: Profile,
    dataset: String,
    project: String,
    daemon_id: String,
    effective_manifest_sha256: String,
    container_id: String,
    volume_instance_id: Uuid,
    volume_created_at: String,
}

#[derive(Serialize)]
struct Image<'a> {
    platform_version: &'a Version,
    manifest_sha256: &'a str,
    reference: String,
}

#[derive(Serialize)]
pub struct ResultState {
    pub plan_sha256: String,
    pub plan: Value,
}

pub fn plan(
    root: &Path,
    deployment_id: Uuid,
    effective: &VerifiedManifest,
    update: Option<&VerifiedManifest>,
    client_version: &Version,
    expected_plan_sha256: Option<&str>,
) -> Result<ResultState, ResetError> {
    let root = DeploymentConfig::normalize_root(root).map_err(|_| ResetError::Target)?;
    let config = DeploymentConfig::load(&root).map_err(|_| ResetError::Target)?;
    if config.profile() != Profile::Demo
        || config.channel() != Channel::Nightly
        || config.deployment_id() != deployment_id
    {
        return Err(ResetError::Target);
    }
    let _lock = lock_operations(&root)?;
    super::ensure_operable(&root)?;
    // Refuse foreign provider state, including orphaned snapshots and journals.
    for name in [
        "installed.release",
        "install.intent",
        "restart-agent.json",
        "restart-receipts-v1.json",
        alpha::SNAPSHOT,
        alpha::component::JOURNAL,
    ] {
        match root.join(name).symlink_metadata() {
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
            _ => return Err(ResetError::Target),
        }
    }
    let registration: Registration = read_json(&root.join(REGISTRATION))?;
    if registration.deployment_id != deployment_id || registration.profile != Profile::Demo {
        return Err(ResetError::Target);
    }
    if registration.schema_version != 1
        || registration.dataset != "synthetic"
        || !valid_project(&registration.project)
        || !full_id(&registration.container_id)
        || registration.volume_instance_id.is_nil()
        || OffsetDateTime::parse(&registration.volume_created_at, &Rfc3339).is_err()
    {
        return Err(ResetError::Registration);
    }

    let version = effective.summary().platform_version;
    let dataset_version = effective
        .demo_dataset_version()
        .ok_or(ResetError::ReleaseState)?;
    if registration.effective_manifest_sha256 != effective.manifest_sha256() {
        return Err(ResetError::ReleaseState);
    }
    let current = image(effective, version, client_version, false)?;
    let candidate = update
        .map(|candidate| {
            if !effective.same_data_contracts(candidate) {
                return Err(ResetError::ReleaseState);
            }
            let candidate = image(candidate, version, client_version, true)?;
            if candidate.reference == current.reference {
                return Err(ResetError::ReleaseState);
            }
            Ok(candidate)
        })
        .transpose()?;

    let image_id = registration.inspect(&root, &current.reference)?;
    let mut prerequisites = vec![
        "close_admission_and_drain_writes",
        "revoke_demo_sessions_and_verify_rejection",
        "stop_registered_service_and_verify_no_writers",
        "revalidate_ownership_under_lock_and_prove_recovery_ready",
    ];
    if candidate.is_some() {
        prerequisites.insert(0, "prefetch_and_verify_optional_update_before_maintenance");
    }
    prerequisites.extend([
        "replace_only_registered_demo_store",
        "start_selected_image_with_admission_closed",
        "seed_versioned_synthetic_dataset",
        "pass_owner_readiness_and_business_smoke",
        "reopen_admission_only_after_pass",
    ]);
    let plan = json!({
        "schema_version": 1,
        "mode": if candidate.is_some() { "reset_with_update" } else { "same_image_reset" },
        "execution_authorized": false,
        "deployment_id": deployment_id,
        "profile": Profile::Demo,
        "project": registration.project,
        "daemon_id": registration.daemon_id,
        "dataset_version": dataset_version,
        "effective": current,
        "optional_update": candidate,
        "stop_candidates": [{"service": SERVICE, "container_id": registration.container_id, "image_id": image_id}],
        "store_candidates": [{
            "volume": registration.volume_name(),
            "instance_id": registration.volume_instance_id,
            "created_at": registration.volume_created_at,
            "mount": "/data"
        }],
        "prerequisites": prerequisites,
    });
    let bytes = serde_json::to_vec(&plan).map_err(|_| ResetError::Registration)?;
    let plan_sha256 = hex::encode(Sha256::digest(bytes));
    if expected_plan_sha256.is_some_and(|expected| expected != plan_sha256) {
        return Err(ResetError::Stale);
    }
    Ok(ResultState { plan_sha256, plan })
}

fn image<'a>(
    manifest: &'a VerifiedManifest,
    from: &Version,
    client: &Version,
    update: bool,
) -> Result<Image<'a>, ResetError> {
    let plan = manifest.plan_update(Channel::Nightly, client, from, Architecture::current()?)?;
    let [image] = plan.images.as_slice() else {
        return Err(ResetError::ReleaseState);
    };
    if image.service != SERVICE
        || (update
            && !matches!(
                plan.change,
                PlannedChange::Upgrade {
                    migration: Migration::None
                }
            ))
    {
        return Err(ResetError::ReleaseState);
    }
    Ok(Image {
        platform_version: plan.to,
        manifest_sha256: manifest.manifest_sha256(),
        reference: image.reference.clone(),
    })
}

fn read_json<T: serde::de::DeserializeOwned>(path: &Path) -> Result<T, ResetError> {
    let bytes = read_private(path)?.ok_or(ResetError::Registration)?;
    serde_json::from_slice(&bytes).map_err(|_| ResetError::Registration)
}

impl Registration {
    fn volume_name(&self) -> String {
        format!("{}_data", self.project)
    }

    fn model(&self, reference: &str) -> Value {
        let labels = json!({
            "io.erp4us.deployment-id": self.deployment_id,
            "io.erp4us.profile": "demo",
            "io.erp4us.dataset": "synthetic",
        });
        let mut volume_labels = labels.clone();
        volume_labels["io.erp4us.volume-instance-id"] = json!(self.volume_instance_id);
        json!({
            "services": {
                SERVICE: {
                    "image": reference,
                    "command": ["sleep", "infinity"],
                    "network_mode": "none",
                    "labels": labels,
                    "volumes": ["data:/data"],
                },
            },
            "volumes": {"data": {"driver": "local", "labels": volume_labels}},
        })
    }

    fn inspect(&self, root: &Path, reference: &str) -> Result<String, ResetError> {
        let path = root.join(MODEL);
        let model: Value = read_json(&path)?;
        if model != self.model(reference) {
            return Err(ResetError::Registration);
        }
        if alpha::daemon_id().map_err(|_| ResetError::Evidence)? != self.daemon_id {
            return Err(ResetError::Evidence);
        }
        let image_id =
            alpha::inspect_fixture_image(reference, true).map_err(|_| ResetError::Evidence)?;

        let project_filter = format!("label=com.docker.compose.project={}", self.project);
        let volume_name = self.volume_name();
        let consumer_filter = format!("volume={volume_name}");
        self.check_inventory(&project_filter, &consumer_filter)?;
        if docker(&["volume", "ls", "-q", "--filter", &project_filter])? != volume_name
            || !docker(&["network", "ls", "-q", "--filter", &project_filter])?.is_empty()
        {
            return Err(ResetError::Evidence);
        }

        let mut compose = local_docker();
        compose
            .args([
                "--host",
                LOCAL_HOST,
                "compose",
                "--project-name",
                &self.project,
            ])
            .args(["--env-file", "/dev/null", "--project-directory"])
            .arg(root)
            .arg("--file")
            .arg(&path)
            .args(["config", "--hash=*"]);
        let hash_output = capture_command(
            compose,
            Duration::from_secs(15),
            4096,
            "hash demo fixture model",
        )?;
        let hash = hash_output
            .trim()
            .strip_prefix("demo-store ")
            .filter(|hash| full_id(hash))
            .ok_or(ResetError::Evidence)?;
        let container = inspect("container", CONTAINER_FIELDS, &self.container_id)?;
        let expected = json!([
            self.container_id,
            self.project,
            SERVICE,
            path,
            root,
            hash,
            "False",
            self.deployment_id,
            "demo",
            "synthetic",
            reference,
            image_id,
            "none",
            false,
            1,
        ]);
        if container != expected
            || inspect("container", MOUNT_FIELDS, &self.container_id)?
                != json!([["volume", volume_name, "/data", true]])
        {
            return Err(ResetError::Evidence);
        }
        let volume = inspect("volume", VOLUME_FIELDS, &volume_name)?;
        if volume
            != json!([
                volume_name,
                "local",
                "local",
                self.project,
                "data",
                self.deployment_id,
                "demo",
                "synthetic",
                self.volume_instance_id,
                self.volume_created_at,
                0,
            ])
        {
            return Err(ResetError::Evidence);
        }
        self.check_inventory(&project_filter, &consumer_filter)?;
        Ok(image_id)
    }

    fn check_inventory(&self, project: &str, consumer: &str) -> Result<(), ResetError> {
        for filter in [project, consumer] {
            if docker(&["container", "ls", "-aq", "--no-trunc", "--filter", filter])?
                != self.container_id
            {
                return Err(ResetError::Evidence);
            }
        }
        Ok(())
    }
}

fn docker(args: &[&str]) -> Result<String, ResetError> {
    alpha::docker(args).map_err(|_| ResetError::Evidence)
}

fn inspect(kind: &str, fields: &str, id: &str) -> Result<Value, ResetError> {
    serde_json::from_str(&docker(&[kind, "inspect", "--format", fields, id])?)
        .map_err(|_| ResetError::Evidence)
}

// Project only required fields; do not read environment values or arbitrary labels.
const CONTAINER_FIELDS: &str = concat!(
    r#"[{{json .Id}},{{json (index .Config.Labels "com.docker.compose.project")}},"#,
    r#"{{json (index .Config.Labels "com.docker.compose.service")}},"#,
    r#"{{json (index .Config.Labels "com.docker.compose.project.config_files")}},"#,
    r#"{{json (index .Config.Labels "com.docker.compose.project.working_dir")}},"#,
    r#"{{json (index .Config.Labels "com.docker.compose.config-hash")}},"#,
    r#"{{json (index .Config.Labels "com.docker.compose.oneoff")}},"#,
    r#"{{json (index .Config.Labels "io.erp4us.deployment-id")}},"#,
    r#"{{json (index .Config.Labels "io.erp4us.profile")}},"#,
    r#"{{json (index .Config.Labels "io.erp4us.dataset")}},{{json .Config.Image}},"#,
    r#"{{json .Image}},{{json .HostConfig.NetworkMode}},{{json .HostConfig.Privileged}},{{len .Mounts}}]"#,
);
const MOUNT_FIELDS: &str = r#"[{{range .Mounts}}[{{json .Type}},{{json .Name}},{{json .Destination}},{{json .RW}}]{{end}}]"#;
const VOLUME_FIELDS: &str = concat!(
    r#"[{{json .Name}},{{json .Driver}},{{json .Scope}},"#,
    r#"{{json (index .Labels "com.docker.compose.project")}},"#,
    r#"{{json (index .Labels "com.docker.compose.volume")}},"#,
    r#"{{json (index .Labels "io.erp4us.deployment-id")}},"#,
    r#"{{json (index .Labels "io.erp4us.profile")}},"#,
    r#"{{json (index .Labels "io.erp4us.dataset")}},"#,
    r#"{{json (index .Labels "io.erp4us.volume-instance-id")}},{{json .CreatedAt}},{{len .Options}}]"#,
);
