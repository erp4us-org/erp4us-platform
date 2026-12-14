use std::{
    collections::{BTreeMap, BTreeSet},
    io::Read,
};

use ed25519_dalek::{Signature, VerifyingKey};
use semver::Version;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use thiserror::Error;
use time::{OffsetDateTime, UtcOffset, format_description::well_known::Rfc3339};

mod bundle;
mod trust;
pub use bundle::{ComponentPlan, ComponentSelection, VerifiedAlphaBundle};
pub(crate) use bundle::{FixtureBaseline, FixtureState};
pub use trust::TrustPolicy;

const MAX_BYTES: u64 = 1024 * 1024;
const SIGNING_CONTEXT: &[u8] = b"erp4us-release-manifest-v1\0";

#[derive(Debug, Error)]
pub enum ReleaseError {
    #[error("cannot read the manifest ({0})")]
    Read(std::io::ErrorKind),
    #[error("manifest exceeds the 1 MiB limit")]
    TooLarge,
    #[error("expected SHA-256 must be 64 lowercase hexadecimal characters")]
    InvalidDigest,
    #[error("manifest SHA-256 does not match the expected value")]
    DigestMismatch,
    #[error("invalid pinned Ed25519 public key")]
    InvalidPublicKey,
    #[error("cannot read the detached signature ({0})")]
    ReadSignature(std::io::ErrorKind),
    #[error("detached signature must contain exactly 64 raw bytes")]
    InvalidSignature,
    #[error("manifest signature did not verify against the pinned key")]
    SignatureMismatch,
    #[error("cannot read the release trust policy ({0})")]
    ReadPolicy(std::io::ErrorKind),
    #[error("release trust policy SHA-256 does not match the operator pin")]
    PolicyMismatch,
    #[error("invalid release trust policy, pin or signature statement")]
    InvalidTrust,
    #[error("release trust policy is not currently valid")]
    InactivePolicy,
    #[error("signer is not authorized for this release channel and workflow")]
    UnauthorizedSigner,
    #[error("invalid manifest JSON (line {0}, column {1})")]
    InvalidJson(usize, usize),
    #[error("unsupported manifest schema or bundle version")]
    UnsupportedSchema,
    #[error("invalid manifest field: {0}")]
    InvalidField(&'static str),
    #[error("release channel does not match the expected channel")]
    ChannelMismatch,
    #[error("this release requires a newer erpctl")]
    ClientTooOld,
    #[error("no supported direct upgrade path from the installed version")]
    UnsupportedUpgrade,
    #[error("the release does not declare support for this host architecture")]
    UnsupportedArchitecture,
    #[error("this provider requires exactly the mongo and master-data release images")]
    UnsupportedImageSet,
    #[error("this operation requires an alpha bundle")]
    BundleRequired,
    #[error("cannot read alpha bundle file {0}")]
    BundleRead(&'static str),
    #[error("alpha bundle SHA-256 mismatch: {0}")]
    BundleDigest(&'static str),
    #[error("invalid alpha bundle field or model: {0}")]
    InvalidBundle(&'static str),
    #[error("development component plan is stale")]
    StaleComponentPlan,
    #[error("incompatible development component plan: {0}")]
    IncompatibleComponent(&'static str),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize, clap::ValueEnum)]
#[serde(rename_all = "lowercase")]
pub enum Channel {
    Nightly,
    Preview,
    Stable,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Architecture {
    Amd64,
    Arm64,
}

impl Architecture {
    pub fn current() -> Result<Self, ReleaseError> {
        match std::env::consts::ARCH {
            "x86_64" => Ok(Self::Amd64),
            "aarch64" => Ok(Self::Arm64),
            _ => Err(ReleaseError::UnsupportedArchitecture),
        }
    }
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Manifest {
    schema_version: u32,
    platform_version: Version,
    channel: Channel,
    git_commit: String,
    created_at: String,
    images: Vec<Image>,
    database_schemas: Vec<ComponentVersion>,
    protocol_versions: Vec<ComponentVersion>,
    #[serde(deserialize_with = "Deserialize::deserialize")]
    demo_dataset_version: Option<Version>,
    min_erpctl_version: Version,
    compatible_architectures: Vec<Architecture>,
    upgrade_paths: Vec<UpgradePath>,
    release_notes: String,
    #[serde(
        default,
        deserialize_with = "bundle::read_binding",
        skip_serializing_if = "Option::is_none"
    )]
    alpha_bundle: Option<bundle::Binding>,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Image {
    service: String,
    service_version: Version,
    repository: String,
    digest: String,
    #[serde(
        default,
        deserialize_with = "present_builds",
        skip_serializing_if = "Option::is_none"
    )]
    builds: Option<ImageBuilds>,
}

fn present_builds<'de, D: serde::Deserializer<'de>>(
    deserializer: D,
) -> Result<Option<ImageBuilds>, D::Error> {
    ImageBuilds::deserialize(deserializer).map(Some)
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct ImageBuilds {
    #[serde(skip_serializing_if = "Option::is_none")]
    amd64: Option<ImageBuild>,
    #[serde(skip_serializing_if = "Option::is_none")]
    arm64: Option<ImageBuild>,
}

impl ImageBuilds {
    fn get(&self, architecture: Architecture) -> Option<&ImageBuild> {
        match architecture {
            Architecture::Amd64 => self.amd64.as_ref(),
            Architecture::Arm64 => self.arm64.as_ref(),
        }
    }

    fn valid(&self, architectures: &[Architecture]) -> bool {
        (self.amd64.is_some() || self.arm64.is_some())
            && [Architecture::Amd64, Architecture::Arm64]
                .into_iter()
                .all(|architecture| {
                    self.get(architecture)
                        .is_none_or(|build| architectures.contains(&architecture) && build.valid())
                })
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ImageBuild {
    manifest_digest: String,
    config_digest: String,
    source_revision: String,
    built_at: Option<String>,
}

impl ImageBuild {
    fn valid(&self) -> bool {
        [&self.manifest_digest, &self.config_digest]
            .into_iter()
            .all(|digest| image_digest(digest))
            && lower_hex(&self.source_revision, 40)
            && self.built_at.as_deref().is_none_or(valid_build_timestamp)
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct ComponentIdentity {
    pub(crate) version: Version,
    pub(crate) image: String,
    pub(crate) build: Option<ImageBuild>,
}

impl ComponentIdentity {
    pub(crate) fn matches_record(&self, image: &str) -> bool {
        self.image == image && self.build.as_ref().is_none_or(ImageBuild::valid)
    }
}

#[derive(Debug, PartialEq, Eq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct ComponentVersion {
    component: String,
    version: Version,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct UpgradePath {
    from: Version,
    migration: Migration,
}

#[derive(Debug, Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Migration {
    None,
    BackupRequired,
    OfflineBackupRequired,
}

pub struct VerifiedManifest {
    manifest: Manifest,
    digest: String,
}

#[derive(Serialize)]
pub struct InstallPlan {
    pub(crate) platform_version: Version,
    #[serde(skip)]
    pub(crate) channel: Channel,
    pub(crate) manifest_sha256: String,
    pub(crate) master_data: String,
    pub(crate) mongo: String,
    #[serde(skip)]
    pub(crate) components: BTreeMap<String, ComponentIdentity>,
    #[serde(skip)]
    pub(crate) data_contracts_sha256: String,
}

impl InstallPlan {
    pub fn platform_version(&self) -> &Version {
        &self.platform_version
    }

    pub fn components(&self) -> &BTreeMap<String, ComponentIdentity> {
        &self.components
    }

    pub fn manifest_sha256(&self) -> &str {
        &self.manifest_sha256
    }
}

#[derive(Serialize)]
pub struct UpdatePlan<'a> {
    pub from: Version,
    pub to: &'a Version,
    pub channel: Channel,
    pub architecture: Architecture,
    pub change: PlannedChange,
    pub(crate) images: Vec<PlannedImage<'a>>,
}

#[derive(Serialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum PlannedChange {
    SameVersion,
    Upgrade { migration: Migration },
}

#[derive(Serialize)]
pub(crate) struct PlannedImage<'a> {
    pub(crate) service: &'a str,
    pub(crate) reference: String,
}

impl PlannedChange {
    pub fn description(&self) -> &'static str {
        match self {
            Self::SameVersion => "Same platform version",
            Self::Upgrade {
                migration: Migration::None,
            } => "Upgrade without a declared migration",
            Self::Upgrade {
                migration: Migration::BackupRequired,
            } => "Upgrade requires a verified backup",
            Self::Upgrade {
                migration: Migration::OfflineBackupRequired,
            } => "Upgrade requires downtime and a verified backup",
        }
    }
}

impl VerifiedManifest {
    pub(crate) fn demo_dataset_version(&self) -> Option<&Version> {
        self.manifest.demo_dataset_version.as_ref()
    }

    pub fn same_data_contracts(&self, other: &Self) -> bool {
        let equal = |left: &[ComponentVersion], right: &[ComponentVersion]| {
            left.len() == right.len() && left.iter().all(|version| right.contains(version))
        };
        equal(
            &self.manifest.database_schemas,
            &other.manifest.database_schemas,
        ) && equal(
            &self.manifest.protocol_versions,
            &other.manifest.protocol_versions,
        ) && self.manifest.demo_dataset_version == other.manifest.demo_dataset_version
    }

    pub fn summary(&self) -> Summary<'_> {
        self.manifest.summary()
    }

    pub fn manifest_sha256(&self) -> &str {
        &self.digest
    }

    pub fn plan_install(
        &self,
        channel: Channel,
        client_version: &Version,
        architecture: Architecture,
    ) -> Result<InstallPlan, ReleaseError> {
        let manifest = &self.manifest;
        self.check_target(channel, client_version, architecture)?;
        if manifest.images.len() != 2 {
            return Err(ReleaseError::UnsupportedImageSet);
        }
        let reference = |service| {
            manifest
                .images
                .iter()
                .find(|image| image.service == service)
                .map(|image| format!("{}@{}", image.repository, image.digest))
                .ok_or(ReleaseError::UnsupportedImageSet)
        };
        Ok(InstallPlan {
            platform_version: manifest.platform_version.clone(),
            channel,
            manifest_sha256: self.digest.clone(),
            master_data: reference("master-data")?,
            mongo: reference("mongo")?,
            components: manifest
                .images
                .iter()
                .map(|image| {
                    (
                        image.service.clone(),
                        ComponentIdentity {
                            version: image.service_version.clone(),
                            image: format!("{}@{}", image.repository, image.digest),
                            build: image
                                .builds
                                .as_ref()
                                .and_then(|builds| builds.get(architecture))
                                .cloned(),
                        },
                    )
                })
                .collect(),
            data_contracts_sha256: manifest.data_contracts_sha256(),
        })
    }

    fn check_target(
        &self,
        channel: Channel,
        client_version: &Version,
        architecture: Architecture,
    ) -> Result<(), ReleaseError> {
        if self.manifest.alpha_bundle.is_some() {
            return Err(ReleaseError::UnsupportedImageSet);
        }
        self.manifest
            .check_selection(Some(channel), client_version, None)?;
        if !self
            .manifest
            .compatible_architectures
            .contains(&architecture)
        {
            return Err(ReleaseError::UnsupportedArchitecture);
        }
        Ok(())
    }

    pub fn plan_update<'a>(
        &'a self,
        channel: Channel,
        client_version: &Version,
        from: &Version,
        architecture: Architecture,
    ) -> Result<UpdatePlan<'a>, ReleaseError> {
        let manifest = &self.manifest;
        self.check_target(channel, client_version, architecture)?;
        let change = if manifest.platform_version == *from {
            PlannedChange::SameVersion
        } else {
            let migration = manifest
                .upgrade_paths
                .iter()
                .find(|path| path.from == *from)
                .ok_or(ReleaseError::UnsupportedUpgrade)?
                .migration;
            PlannedChange::Upgrade { migration }
        };
        Ok(UpdatePlan {
            from: from.clone(),
            to: &manifest.platform_version,
            channel,
            architecture,
            change,
            images: manifest
                .images
                .iter()
                .map(|image| PlannedImage {
                    service: &image.service,
                    reference: format!("{}@{}", image.repository, image.digest),
                })
                .collect(),
        })
    }
}

pub struct SignatureCheck {
    key: VerifyingKey,
    signature: Signature,
}

impl SignatureCheck {
    pub fn read(public_key: &str, reader: impl Read) -> Result<Self, ReleaseError> {
        let key = parse_public_key(public_key)?;
        let mut signature = Vec::new();
        reader
            .take(65)
            .read_to_end(&mut signature)
            .map_err(|error| ReleaseError::ReadSignature(error.kind()))?;
        let signature =
            Signature::from_slice(&signature).map_err(|_| ReleaseError::InvalidSignature)?;
        Ok(Self { key, signature })
    }

    fn verify(&self, digest: &[u8]) -> Result<(), ReleaseError> {
        self.key
            .verify_strict(&[SIGNING_CONTEXT, digest].concat(), &self.signature)
            .map_err(|_| ReleaseError::SignatureMismatch)
    }
}

fn parse_public_key(public_key: &str) -> Result<VerifyingKey, ReleaseError> {
    let mut key = [0; 32];
    if !lower_hex(public_key, 64) || hex::decode_to_slice(public_key, &mut key).is_err() {
        return Err(ReleaseError::InvalidPublicKey);
    }
    let key = VerifyingKey::from_bytes(&key).map_err(|_| ReleaseError::InvalidPublicKey)?;
    if key.is_weak() {
        return Err(ReleaseError::InvalidPublicKey);
    }
    Ok(key)
}

impl Manifest {
    fn data_contracts_sha256(&self) -> String {
        fn ordered(components: &[ComponentVersion]) -> BTreeMap<&str, &Version> {
            components
                .iter()
                .map(|entry| (entry.component.as_str(), &entry.version))
                .collect()
        }
        let contracts = serde_json::json!([
            ordered(&self.database_schemas),
            ordered(&self.protocol_versions),
            self.demo_dataset_version,
        ]);
        hex::encode(Sha256::digest(contracts.to_string().as_bytes()))
    }

    /// Validate structure and any caller-supplied digest or independently pinned signer.
    pub fn read(
        reader: impl Read,
        expected_sha256: Option<&str>,
        signature: Option<&SignatureCheck>,
    ) -> Result<Self, ReleaseError> {
        let bytes = read_manifest_bytes(reader)?;
        if expected_sha256.is_some() || signature.is_some() {
            let digest = Sha256::digest(&bytes);
            if let Some(expected) = expected_sha256 {
                if !lower_hex(expected, 64) {
                    return Err(ReleaseError::InvalidDigest);
                }
                if hex::encode(digest.as_slice()) != expected {
                    return Err(ReleaseError::DigestMismatch);
                }
            }
            if let Some(signature) = signature {
                signature.verify(&digest)?;
            }
        }

        Self::parse(&bytes)
    }

    fn parse(bytes: &[u8]) -> Result<Self, ReleaseError> {
        let manifest: Self = serde_json::from_slice(bytes)
            .map_err(|error| ReleaseError::InvalidJson(error.line(), error.column()))?;
        manifest.validate()?;
        Ok(manifest)
    }

    pub fn check_selection(
        &self,
        expected_channel: Option<Channel>,
        client_version: &Version,
        installed_version: Option<&Version>,
    ) -> Result<(), ReleaseError> {
        if expected_channel.is_some_and(|channel| channel != self.channel) {
            return Err(ReleaseError::ChannelMismatch);
        }
        if client_version
            .cmp_precedence(&self.min_erpctl_version)
            .is_lt()
        {
            return Err(ReleaseError::ClientTooOld);
        }
        if let Some(installed) = installed_version
            && self.platform_version != *installed
            && !self
                .upgrade_paths
                .iter()
                .any(|path| path.from == *installed)
        {
            return Err(ReleaseError::UnsupportedUpgrade);
        }
        Ok(())
    }

    pub fn summary(&self) -> Summary<'_> {
        Summary {
            platform_version: &self.platform_version,
            channel: self.channel,
            images: self.images.len(),
        }
    }

    fn validate(&self) -> Result<(), ReleaseError> {
        match (self.schema_version, &self.alpha_bundle) {
            (1 | 3, None) => {}
            (2, Some(binding)) => binding.validate(self)?,
            _ => return Err(ReleaseError::UnsupportedSchema),
        }
        if self.schema_version == 3
            && self
                .min_erpctl_version
                .cmp_precedence(&Version::new(0, 2, 0))
                .is_lt()
        {
            return Err(ReleaseError::InvalidField("min_erpctl_version"));
        }
        if !self.platform_version.build.is_empty()
            || (self.channel == Channel::Stable) != self.platform_version.pre.is_empty()
        {
            return Err(ReleaseError::InvalidField("platform_version"));
        }
        if !lower_hex(&self.git_commit, 40) {
            return Err(ReleaseError::InvalidField("git_commit"));
        }
        if !utc_timestamp(&self.created_at) {
            return Err(ReleaseError::InvalidField("created_at"));
        }
        let mut services = BTreeSet::new();
        if self.images.is_empty()
            || self.images.iter().any(|image| {
                !identifier(&image.service)
                    || !services.insert(&image.service)
                    || !valid_repository(&image.repository)
                    || !image_digest(&image.digest)
                    || image.builds.as_ref().is_some_and(|builds| {
                        self.schema_version != 3 || !builds.valid(&self.compatible_architectures)
                    })
            })
        {
            return Err(ReleaseError::InvalidField("images"));
        }
        for (field, components) in [
            ("database_schemas", &self.database_schemas),
            ("protocol_versions", &self.protocol_versions),
        ] {
            let mut names = BTreeSet::new();
            if components.is_empty()
                || !components
                    .iter()
                    .all(|item| identifier(&item.component) && names.insert(&item.component))
            {
                return Err(ReleaseError::InvalidField(field));
            }
        }
        let architectures: BTreeSet<_> = self.compatible_architectures.iter().collect();
        if architectures.is_empty() || architectures.len() != self.compatible_architectures.len() {
            return Err(ReleaseError::InvalidField("compatible_architectures"));
        }
        let mut sources = BTreeSet::new();
        if self.upgrade_paths.iter().any(|path| {
            !path.from.build.is_empty()
                || !path.from.cmp_precedence(&self.platform_version).is_lt()
                || !sources.insert(&path.from)
        }) {
            return Err(ReleaseError::InvalidField("upgrade_paths"));
        }
        if self.release_notes.trim().is_empty() {
            return Err(ReleaseError::InvalidField("release_notes"));
        }
        Ok(())
    }
}

#[derive(Serialize)]
pub struct Summary<'a> {
    pub platform_version: &'a Version,
    pub channel: Channel,
    pub images: usize,
}

impl Channel {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Nightly => "nightly",
            Self::Preview => "preview",
            Self::Stable => "stable",
        }
    }
}

fn read_manifest_bytes(reader: impl Read) -> Result<Vec<u8>, ReleaseError> {
    let mut bytes = Vec::new();
    reader
        .take(MAX_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(|error| ReleaseError::Read(error.kind()))?;
    if bytes.len() as u64 > MAX_BYTES {
        return Err(ReleaseError::TooLarge);
    }
    Ok(bytes)
}

pub(crate) fn lower_hex(value: &str, width: usize) -> bool {
    value.len() == width
        && value
            .bytes()
            .all(|byte| byte.is_ascii_digit() || matches!(byte, b'a'..=b'f'))
}

fn image_digest(value: &str) -> bool {
    value
        .strip_prefix("sha256:")
        .is_some_and(|hex| lower_hex(hex, 64))
}

fn utc_timestamp(value: &str) -> bool {
    OffsetDateTime::parse(value, &Rfc3339).is_ok_and(|value| value.offset() == UtcOffset::UTC)
}

fn valid_build_timestamp(value: &str) -> bool {
    let Some(date_time) = value
        .strip_suffix('Z')
        .or_else(|| value.strip_suffix("+00:00"))
    else {
        return false;
    };
    date_time.len() <= 29 && date_time.contains('T') && utc_timestamp(value)
}

fn identifier(value: &str) -> bool {
    value.split('-').all(alphanumeric)
}

fn alphanumeric(value: &str) -> bool {
    !value.is_empty()
        && value
            .bytes()
            .all(|byte| byte.is_ascii_lowercase() || byte.is_ascii_digit())
}

pub(crate) fn pinned_reference(value: &str) -> bool {
    value
        .split_once("@sha256:")
        .is_some_and(|(repository, digest)| valid_repository(repository) && lower_hex(digest, 64))
}

fn valid_repository(value: &str) -> bool {
    let Some((registry, path)) = value.split_once('/') else {
        return false;
    };
    let host = match registry.split_once(':') {
        Some((host, port))
            if !port.is_empty()
                && port.bytes().all(|byte| byte.is_ascii_digit())
                && port.parse::<u16>().is_ok_and(|value| value != 0) =>
        {
            host
        }
        Some(_) => return false,
        None => registry,
    };
    value.len() <= 255
        && host.contains('.')
        && host.split('.').all(identifier)
        && path
            .split('/')
            .all(|segment| segment.split(['.', '-', '_']).all(alphanumeric))
}
