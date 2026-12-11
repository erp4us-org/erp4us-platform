use std::{
    collections::{BTreeMap, BTreeSet},
    fs::File,
    io::{BufRead, BufReader, Read},
    path::Path,
};

use semver::Version;
use serde::{Deserialize, Deserializer, Serialize, de};
use sha2::{Digest, Sha256};

use super::{
    Architecture, Channel, Manifest, ReleaseError, VerifiedManifest, identifier, lower_hex,
};

mod component;
mod restricted_development;
pub use component::{ComponentPlan, ComponentSelection};

const DOCUMENT_LIMIT: u64 = 1024 * 1024;
const BINARY_LIMIT: u64 = 128 * 1024 * 1024;

pub struct VerifiedAlphaBundle {
    pub compose: Vec<u8>,
    pub minimum_free_bytes: u64,
}

pub(crate) struct FixtureBaseline {
    pub snapshot: Vec<u8>,
    pub images: BTreeMap<String, String>,
    pub services: BTreeMap<String, FixtureService>,
    pub volumes: BTreeSet<String>,
}

impl FixtureBaseline {
    pub(crate) fn override_snapshot(
        &self,
        service: &str,
        reference: &str,
    ) -> Result<Vec<u8>, ReleaseError> {
        let invalid = ReleaseError::InvalidBundle("fixture override snapshot");
        let mut model: Compose = serde_json::from_slice(&self.snapshot).map_err(|_| invalid)?;
        model
            .services
            .get_mut(service)
            .ok_or(ReleaseError::InvalidBundle("fixture override service"))?
            .image = reference.to_owned();
        model.snapshot()
    }
}

pub(crate) struct FixtureService {
    pub role: String,
    pub expected_state: FixtureState,
    pub mounts: BTreeMap<String, (String, bool)>,
    pub selective_update: bool,
}

pub(crate) enum FixtureState {
    Running,
    Healthy,
    Completed,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Binding {
    schema_version: u32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    profile: Option<BundleProfile>,
    compose_sha256: String,
    erpctl_sha256: String,
    inventory_sha256: String,
    minimum_free_bytes: u64,
    services: Vec<ServiceRole>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    development_override: Option<component::Compatibility>,
}

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq, Serialize)]
#[serde(rename_all = "kebab-case")]
enum BundleProfile {
    RestrictedDevelopmentAlpha,
    DomainAlphaRehearsal,
    DomainAlphaPrivate,
    Alpha3RestrictedPrivate,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct ServiceRole {
    service: String,
    image_role: String,
}

pub(super) fn read_binding<'de, D: Deserializer<'de>>(
    deserializer: D,
) -> Result<Option<Binding>, D::Error> {
    Binding::deserialize(deserializer).map(Some)
}

impl Binding {
    pub(super) fn validate(&self, manifest: &Manifest) -> Result<(), ReleaseError> {
        let version = &manifest.platform_version;
        let alpha_version = if self.profile == Some(BundleProfile::Alpha3RestrictedPrivate) {
            matches!(version.pre.as_str(), "alpha.3-rc.1" | "alpha.3-rc.2")
                && version.build.is_empty()
        } else {
            version
                .pre
                .as_str()
                .strip_prefix("alpha.")
                .is_some_and(|number| number.parse::<u64>().is_ok_and(|number| number > 0))
        };
        if !matches!(self.schema_version, 1 | 2) {
            return Err(ReleaseError::UnsupportedSchema);
        }
        if self.profile.is_some()
            && (self.schema_version != 2 || self.development_override.is_some())
        {
            return Err(ReleaseError::InvalidBundle("alpha_bundle profile"));
        }
        if manifest.channel != Channel::Nightly
            || (version.major, version.minor, version.patch) != (0, 1, 0)
            || !alpha_version
            || manifest.compatible_architectures != [Architecture::Amd64]
            || !manifest.upgrade_paths.is_empty()
            || self.minimum_free_bytes == 0
            || [
                &self.compose_sha256,
                &self.erpctl_sha256,
                &self.inventory_sha256,
            ]
            .iter()
            .any(|value| !lower_hex(value, 64))
        {
            return Err(ReleaseError::InvalidBundle("alpha_bundle"));
        }

        let mut services = BTreeSet::new();
        let roles: BTreeSet<_> = manifest.images.iter().map(|image| &image.service).collect();
        let mut used_roles = BTreeSet::new();
        for binding in &self.services {
            if !identifier(&binding.service)
                || !services.insert(&binding.service)
                || !roles.contains(&binding.image_role)
            {
                return Err(ReleaseError::InvalidBundle("service roles"));
            }
            used_roles.insert(&binding.image_role);
        }
        if used_roles != roles {
            return Err(ReleaseError::InvalidBundle("service roles"));
        }
        if let Some(compatibility) = &self.development_override {
            compatibility.validate(self.schema_version, manifest)?;
        }
        Ok(())
    }
}

/// This inventory binds producer claims to the signed release. Its contents do not
/// attest to a run having succeeded or to the evidence having been reviewed.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Inventory {
    schema_version: u32,
    #[serde(default)]
    review_sha256: Option<String>,
    images: Vec<Producer>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Producer {
    image_role: String,
    #[serde(default)]
    image: Option<String>,
    source_repository: String,
    source_revision: String,
    workflow: String,
    run_id: u64,
    run_attempt: u32,
    evidence: Evidence,
}

#[derive(Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum Evidence {
    Fixture {
        build_metadata_sha256: String,
    },
    Candidate {
        provenance_sha256: String,
        sbom_sha256: String,
        scan_sha256: String,
        #[serde(default)]
        run_sha256: Option<String>,
    },
}

impl Inventory {
    fn validate(&self, manifest: &Manifest, binding: &Binding) -> Result<(), ReleaseError> {
        let mut roles = BTreeSet::new();
        let candidate_intake = self.schema_version == 2;
        if !matches!(self.schema_version, 1 | 2)
            || (candidate_intake
                && !self
                    .review_sha256
                    .as_ref()
                    .is_some_and(|pin| lower_hex(pin, 64)))
            || (!candidate_intake && self.review_sha256.is_some())
            || self.images.len() != manifest.images.len()
            || self.images.iter().any(|producer| {
                let evidence_valid = match &producer.evidence {
                    Evidence::Fixture {
                        build_metadata_sha256,
                    } => !candidate_intake && lower_hex(build_metadata_sha256, 64),
                    Evidence::Candidate {
                        provenance_sha256,
                        sbom_sha256,
                        scan_sha256,
                        run_sha256,
                    } => {
                        (if candidate_intake {
                            run_sha256.as_ref().is_some_and(|pin| lower_hex(pin, 64))
                        } else {
                            binding.schema_version == 1 && run_sha256.is_none()
                        }) && [provenance_sha256, sbom_sha256, scan_sha256]
                            .iter()
                            .all(|digest| lower_hex(digest, 64))
                    }
                };
                !roles.insert(&producer.image_role)
                    || !manifest.images.iter().any(|image| {
                        image.service == producer.image_role
                            && if candidate_intake {
                                producer.image.as_ref().is_some_and(|reference| {
                                    *reference == format!("{}@{}", image.repository, image.digest)
                                })
                            } else {
                                producer.image.is_none()
                            }
                    })
                    || !super::valid_repository(&producer.source_repository)
                    || !lower_hex(&producer.source_revision, 40)
                    || producer.workflow.is_empty()
                    || !producer
                        .workflow
                        .bytes()
                        .all(|byte| byte.is_ascii_graphic())
                    || producer.run_id == 0
                    || producer.run_attempt == 0
                    || !evidence_valid
            })
        {
            return Err(ReleaseError::InvalidBundle("inventory.json"));
        }
        Ok(())
    }
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Compose {
    #[serde(deserialize_with = "unique_map")]
    services: BTreeMap<String, Service>,
    #[serde(
        default,
        deserialize_with = "unique_map",
        skip_serializing_if = "BTreeMap::is_empty"
    )]
    volumes: BTreeMap<String, LocalVolume>,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Service {
    image: String,
    platform: String,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    command: Vec<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    entrypoint: Vec<String>,
    #[serde(
        default,
        deserialize_with = "unique_map",
        skip_serializing_if = "BTreeMap::is_empty"
    )]
    environment: BTreeMap<String, EnvironmentValue>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    healthcheck: Option<Healthcheck>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    read_only: Option<bool>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    cap_drop: Vec<DropCapability>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    security_opt: Vec<SecurityOption>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    tmpfs: Vec<Tmpfs>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    restart: Option<Restart>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    ports: Vec<Port>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    volumes: Vec<Mount>,
    #[serde(
        default,
        deserialize_with = "unique_map",
        skip_serializing_if = "BTreeMap::is_empty"
    )]
    depends_on: BTreeMap<String, Dependency>,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Port {
    target: u16,
    published: String,
    host_ip: String,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Mount {
    #[serde(rename = "type")]
    kind: VolumeType,
    source: String,
    target: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    read_only: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    volume: Option<VolumeOptions>,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct VolumeOptions {
    nocopy: bool,
}

#[derive(Deserialize, Serialize)]
#[serde(untagged, deny_unknown_fields)]
enum EnvironmentValue {
    Literal(String),
    Secret {
        secret: String,
        #[serde(default)]
        prefix: String,
        #[serde(default)]
        suffix: String,
    },
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Healthcheck {
    test: Vec<String>,
    interval: String,
    timeout: String,
    retries: u8,
}

#[derive(Deserialize, Serialize)]
enum DropCapability {
    #[serde(rename = "ALL")]
    All,
}

#[derive(Deserialize, Serialize)]
enum SecurityOption {
    #[serde(rename = "no-new-privileges:true")]
    NoNewPrivileges,
}

#[derive(Deserialize, Serialize)]
enum Tmpfs {
    #[serde(rename = "/tmp:uid=101,gid=101,mode=0700")]
    UiTemp,
}

#[derive(Deserialize, Serialize)]
enum Restart {
    #[serde(rename = "on-failure")]
    OnFailure,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
enum VolumeType {
    Volume,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct LocalVolume {}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Dependency {
    condition: Condition,
}

#[derive(Clone, Copy, Deserialize, Serialize)]
enum Condition {
    #[serde(rename = "service_started")]
    Started,
    #[serde(rename = "service_completed_successfully")]
    CompletedSuccessfully,
    #[serde(rename = "service_healthy")]
    Healthy,
}

fn unique_map<'de, D, V>(deserializer: D) -> Result<BTreeMap<String, V>, D::Error>
where
    D: Deserializer<'de>,
    V: Deserialize<'de>,
{
    struct UniqueMap<V>(std::marker::PhantomData<V>);
    impl<'de, V: Deserialize<'de>> de::Visitor<'de> for UniqueMap<V> {
        type Value = BTreeMap<String, V>;

        fn expecting(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
            formatter.write_str("an object with unique keys")
        }

        fn visit_map<A: de::MapAccess<'de>>(self, mut entries: A) -> Result<Self::Value, A::Error> {
            let mut result = BTreeMap::new();
            while let Some((key, value)) = entries.next_entry()? {
                if result.insert(key, value).is_some() {
                    return Err(de::Error::custom("duplicate object key"));
                }
            }
            Ok(result)
        }
    }
    deserializer.deserialize_map(UniqueMap(std::marker::PhantomData))
}

impl Compose {
    fn validate(&self, binding: &Binding, manifest: &Manifest) -> Result<(), ReleaseError> {
        if self.services.len() != binding.services.len() {
            return Err(ReleaseError::InvalidBundle("Compose service roles"));
        }
        for role in &binding.services {
            let service = self
                .services
                .get(&role.service)
                .ok_or(ReleaseError::InvalidBundle("Compose service roles"))?;
            if binding.schema_version == 1 && service.uses_runtime_profile() {
                return Err(ReleaseError::InvalidBundle("Compose profile version"));
            }
            service.validate_runtime()?;
            if service.platform != "linux/amd64"
                || !manifest.images.iter().any(|image| {
                    image.service == role.image_role
                        && service.image == format!("{}@{}", image.repository, image.digest)
                })
            {
                return Err(ReleaseError::InvalidBundle("Compose image or platform"));
            }
            if service.ports.iter().any(|port| {
                !matches!(port.host_ip.as_str(), "127.0.0.1" | "::1")
                    || port.target == 0
                    || !port
                        .published
                        .parse::<u16>()
                        .is_ok_and(|number| number > 0 && number.to_string() == port.published)
            }) {
                return Err(ReleaseError::InvalidBundle("Compose published port"));
            }
            let mut targets = BTreeSet::new();
            if service.volumes.iter().any(|mount| {
                !self.volumes.contains_key(&mount.source)
                    || !targets.insert(&mount.target)
                    || !valid_mount_target(&mount.target)
            }) {
                return Err(ReleaseError::InvalidBundle("Compose volume mount"));
            }
            if service.depends_on.iter().any(|(name, dependency)| {
                self.services.get(name).is_none_or(|target| {
                    matches!(dependency.condition, Condition::Healthy)
                        && target.healthcheck.is_none()
                })
            }) {
                return Err(ReleaseError::InvalidBundle("Compose dependency"));
            }
        }
        if self.volumes.keys().any(|name| !identifier(name)) {
            return Err(ReleaseError::InvalidBundle("Compose volume name"));
        }
        let mut ready = BTreeSet::new();
        while ready.len() < self.services.len() {
            let previous = ready.len();
            for (name, service) in &self.services {
                if service
                    .depends_on
                    .keys()
                    .all(|target| ready.contains(target))
                {
                    ready.insert(name);
                }
            }
            if ready.len() == previous {
                return Err(ReleaseError::InvalidBundle("Compose dependency cycle"));
            }
        }
        Ok(())
    }

    fn configure(&mut self, operator_config: Option<&Path>) -> Result<(), ReleaseError> {
        let inputs = match operator_config {
            Some(path) => read_operator_config(path)?,
            None => OperatorConfig::default(),
        };
        let mut used = BTreeSet::new();
        for service in self.services.values_mut() {
            for value in service.environment.values_mut() {
                if let EnvironmentValue::Secret {
                    secret,
                    prefix,
                    suffix,
                } = value
                {
                    let token = inputs.secrets.get(secret).ok_or(OPERATOR_CONFIG_ERROR)?;
                    used.insert(secret.clone());
                    *value = EnvironmentValue::Literal(format!("{prefix}{token}{suffix}"));
                }
            }
        }
        if used.len() != inputs.secrets.len() {
            return Err(OPERATOR_CONFIG_ERROR);
        }
        Ok(())
    }
}

impl Service {
    fn uses_runtime_profile(&self) -> bool {
        !self.entrypoint.is_empty()
            || !self.environment.is_empty()
            || self.healthcheck.is_some()
            || self.read_only.is_some()
            || !self.cap_drop.is_empty()
            || !self.security_opt.is_empty()
            || !self.tmpfs.is_empty()
            || self.restart.is_some()
            || self
                .volumes
                .iter()
                .any(|mount| mount.read_only.is_some() || mount.volume.is_some())
            || self
                .depends_on
                .values()
                .any(|dep| matches!(dep.condition, Condition::Healthy))
    }

    fn validate_runtime(&self) -> Result<(), ReleaseError> {
        if self.cap_drop.len() > 1 || self.security_opt.len() > 1 || self.tmpfs.len() > 1 {
            return Err(ReleaseError::InvalidBundle("Compose runtime options"));
        }
        if self.environment.iter().any(|(name, value)| {
            !valid_env_name(name)
                || match value {
                    EnvironmentValue::Literal(value) => !literal_env(value),
                    EnvironmentValue::Secret {
                        secret,
                        prefix,
                        suffix,
                    } => !valid_env_name(secret) || !literal_env(prefix) || !literal_env(suffix),
                }
        }) {
            return Err(ReleaseError::InvalidBundle("Compose environment"));
        }
        if let Some(health) = &self.healthcheck
            && (health.test.len() < 2
                || health.test[0] != "CMD"
                || health.test[1].is_empty()
                || !seconds(&health.interval)
                || !seconds(&health.timeout)
                || !(1..=60).contains(&health.retries))
        {
            return Err(ReleaseError::InvalidBundle("Compose healthcheck"));
        }
        Ok(())
    }
}

fn seconds(value: &str) -> bool {
    value.strip_suffix('s').is_some_and(|number| {
        number
            .parse::<u16>()
            .is_ok_and(|seconds| (1..=300).contains(&seconds) && seconds.to_string() == number)
    })
}

fn valid_mount_target(path: &str) -> bool {
    path.strip_prefix('/').is_some_and(|path| {
        path.split('/').all(|segment| {
            !matches!(segment, "" | "." | ".." | "docker.sock")
                && segment
                    .bytes()
                    .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'.' | b'-' | b'_'))
        }) && !matches!(path.split('/').next(), Some("proc" | "sys" | "dev" | "run"))
            && path != "var/run"
            && !path.starts_with("var/run/")
    })
}

fn valid_env_name(name: &str) -> bool {
    name.bytes()
        .next()
        .is_some_and(|first| first.is_ascii_uppercase())
        && name
            .bytes()
            .all(|byte| byte.is_ascii_uppercase() || byte.is_ascii_digit() || byte == b'_')
}

fn literal_env(value: &str) -> bool {
    value
        .bytes()
        .all(|byte| byte == b' ' || (byte.is_ascii_graphic() && byte != b'$'))
}

#[derive(Default, Deserialize)]
#[serde(deny_unknown_fields)]
struct OperatorConfig {
    #[serde(deserialize_with = "unique_map")]
    secrets: BTreeMap<String, String>,
}

const OPERATOR_CONFIG_ERROR: ReleaseError = ReleaseError::InvalidBundle("operator configuration");

fn read_operator_config(path: &Path) -> Result<OperatorConfig, ReleaseError> {
    if !path
        .symlink_metadata()
        .is_ok_and(|metadata| metadata.is_file())
    {
        return Err(OPERATOR_CONFIG_ERROR);
    }
    let file = File::open(path).map_err(|_| OPERATOR_CONFIG_ERROR)?;
    let mut bytes = Vec::new();
    file.take(DOCUMENT_LIMIT + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| OPERATOR_CONFIG_ERROR)?;
    if bytes.len() as u64 > DOCUMENT_LIMIT {
        return Err(OPERATOR_CONFIG_ERROR);
    }
    let config: OperatorConfig =
        serde_json::from_slice(&bytes).map_err(|_| OPERATOR_CONFIG_ERROR)?;
    if config.secrets.values().any(|token| !lower_hex(token, 64)) {
        return Err(OPERATOR_CONFIG_ERROR);
    }
    Ok(config)
}

impl VerifiedManifest {
    pub fn has_scoped_alpha_profile(&self) -> bool {
        self.manifest
            .alpha_bundle
            .as_ref()
            .is_some_and(|binding| binding.profile.is_some())
    }

    pub(crate) fn fixture_baseline(
        &self,
        directory: &Path,
        client_version: &Version,
        operator_config: Option<&Path>,
    ) -> Result<FixtureBaseline, ReleaseError> {
        let binding = self
            .manifest
            .alpha_bundle
            .as_ref()
            .ok_or(ReleaseError::BundleRequired)?;
        let (mut model, inventory) = self.read_alpha_model(directory, client_version)?;
        if binding.development_override.is_some()
            || binding.schema_version != 2
            || !inventory
                .images
                .iter()
                .all(|image| matches!(image.evidence, Evidence::Fixture { .. }))
        {
            return Err(ReleaseError::InvalidBundle(
                "baseline requires a curated profile 2 fixture",
            ));
        }
        model.configure(operator_config)?;
        let jobs: BTreeSet<_> = model
            .services
            .values()
            .flat_map(|service| {
                service.depends_on.iter().filter_map(|(name, dependency)| {
                    matches!(dependency.condition, Condition::CompletedSuccessfully).then_some(name)
                })
            })
            .collect();
        let mut images = BTreeMap::new();
        let mut services = BTreeMap::new();
        for role in &binding.services {
            let service = model
                .services
                .get(&role.service)
                .ok_or(ReleaseError::InvalidBundle("Compose service roles"))?;
            images.insert(role.image_role.clone(), service.image.clone());
            let expected_state = if jobs.contains(&role.service) {
                FixtureState::Completed
            } else if service.healthcheck.is_some() {
                FixtureState::Healthy
            } else {
                FixtureState::Running
            };
            services.insert(
                role.service.clone(),
                FixtureService {
                    role: role.image_role.clone(),
                    selective_update: matches!(expected_state, FixtureState::Healthy)
                        && service.volumes.iter().all(|mount| {
                            mount.read_only == Some(true)
                                && mount.volume.as_ref().is_some_and(|options| options.nocopy)
                        }),
                    expected_state,
                    mounts: service
                        .volumes
                        .iter()
                        .map(|mount| {
                            (
                                mount.target.clone(),
                                (mount.source.clone(), !mount.read_only.unwrap_or(false)),
                            )
                        })
                        .collect(),
                },
            );
        }
        Ok(FixtureBaseline {
            snapshot: model.snapshot()?,
            images,
            services,
            volumes: model.volumes.keys().cloned().collect(),
        })
    }

    /// Validate release-owned inputs and return the validated Compose snapshot.
    /// This operation never invokes Compose or executes any bundled file.
    pub fn verify_alpha_bundle(
        &self,
        directory: &Path,
        client_version: &Version,
    ) -> Result<VerifiedAlphaBundle, ReleaseError> {
        self.configure_alpha_bundle(directory, client_version, None)
    }

    pub fn configure_alpha_bundle(
        &self,
        directory: &Path,
        client_version: &Version,
        operator_config: Option<&Path>,
    ) -> Result<VerifiedAlphaBundle, ReleaseError> {
        let binding = self
            .manifest
            .alpha_bundle
            .as_ref()
            .ok_or(ReleaseError::BundleRequired)?;
        if binding.development_override.is_some() {
            return Err(ReleaseError::InvalidBundle(
                "development override is plan-only",
            ));
        }
        let (mut compose, _) = self.read_alpha_model(directory, client_version)?;
        if operator_config.is_some() && binding.schema_version != 2 {
            return Err(OPERATOR_CONFIG_ERROR);
        }
        compose.configure(operator_config)?;
        Ok(VerifiedAlphaBundle {
            compose: compose.snapshot()?,
            minimum_free_bytes: binding.minimum_free_bytes,
        })
    }

    fn read_alpha_model(
        &self,
        directory: &Path,
        client_version: &Version,
    ) -> Result<(Compose, Inventory), ReleaseError> {
        if self.has_scoped_alpha_profile() {
            return Err(ReleaseError::InvalidBundle(
                "explicit alpha profile required",
            ));
        }
        let binding = self
            .manifest
            .alpha_bundle
            .as_ref()
            .ok_or(ReleaseError::BundleRequired)?;
        let (compose, inventory) = self.read_alpha_inputs(directory, client_version)?;
        let inventory: Inventory = serde_json::from_slice(&inventory)
            .map_err(|_| ReleaseError::InvalidBundle("inventory.json"))?;
        inventory.validate(&self.manifest, binding)?;
        Ok((compose, inventory))
    }

    fn read_alpha_inputs(
        &self,
        directory: &Path,
        client_version: &Version,
    ) -> Result<(Compose, Vec<u8>), ReleaseError> {
        let manifest = &self.manifest;
        let binding = manifest
            .alpha_bundle
            .as_ref()
            .ok_or(ReleaseError::BundleRequired)?;
        manifest.check_selection(Some(Channel::Nightly), client_version, None)?;

        let compose = read_bound(
            directory,
            "compose.json",
            &binding.compose_sha256,
            DOCUMENT_LIMIT,
        )?;
        let inventory = read_bound(
            directory,
            "inventory.json",
            &binding.inventory_sha256,
            DOCUMENT_LIMIT,
        )?;
        let mut binary = BufReader::new(open_bound(directory, "erpctl")?.take(BINARY_LIMIT + 1));
        let mut digest = Sha256::new();
        let mut size = 0;
        loop {
            let bytes = binary
                .fill_buf()
                .map_err(|_| ReleaseError::BundleRead("erpctl"))?;
            if bytes.is_empty() {
                break;
            }
            digest.update(bytes);
            let count = bytes.len();
            size += count as u64;
            binary.consume(count);
        }
        if size == 0 || size > BINARY_LIMIT {
            return Err(ReleaseError::BundleRead("erpctl"));
        }
        check_digest(digest, &binding.erpctl_sha256, "erpctl")?;

        let compose: Compose = serde_json::from_slice(&compose)
            .map_err(|_| ReleaseError::InvalidBundle("Compose JSON profile"))?;
        compose.validate(binding, manifest)?;
        compose.snapshot()?;
        Ok((compose, inventory))
    }
}

impl Compose {
    fn snapshot(&self) -> Result<Vec<u8>, ReleaseError> {
        // Check the typed model, including markers encoded as Unicode escapes on input.
        let snapshot = serde_json::to_vec_pretty(self)
            .map_err(|_| ReleaseError::InvalidBundle("Compose JSON profile"))?;
        if snapshot.contains(&b'$') {
            return Err(ReleaseError::InvalidBundle("Compose interpolation"));
        }
        Ok(snapshot)
    }
}

fn open_bound(directory: &Path, name: &'static str) -> Result<File, ReleaseError> {
    let path = directory.join(name);
    if !path
        .symlink_metadata()
        .is_ok_and(|metadata| metadata.is_file())
    {
        return Err(ReleaseError::BundleRead(name));
    }
    File::open(path).map_err(|_| ReleaseError::BundleRead(name))
}

fn read_bound(
    directory: &Path,
    name: &'static str,
    expected: &str,
    max: u64,
) -> Result<Vec<u8>, ReleaseError> {
    let mut bytes = Vec::new();
    open_bound(directory, name)?
        .take(max + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| ReleaseError::BundleRead(name))?;
    if bytes.len() as u64 > max {
        return Err(ReleaseError::BundleRead(name));
    }
    let mut digest = Sha256::new();
    digest.update(&bytes);
    check_digest(digest, expected, name)?;
    Ok(bytes)
}

fn check_digest(digest: Sha256, expected: &str, name: &'static str) -> Result<(), ReleaseError> {
    if hex::encode(digest.finalize()) != expected {
        return Err(ReleaseError::BundleDigest(name));
    }
    Ok(())
}
