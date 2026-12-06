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

const DOCUMENT_LIMIT: u64 = 1024 * 1024;
const BINARY_LIMIT: u64 = 128 * 1024 * 1024;

pub struct VerifiedAlphaBundle {
    pub compose: Vec<u8>,
    pub minimum_free_bytes: u64,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Binding {
    schema_version: u32,
    compose_sha256: String,
    erpctl_sha256: String,
    inventory_sha256: String,
    minimum_free_bytes: u64,
    services: Vec<ServiceRole>,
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
        if self.schema_version != 1 {
            return Err(ReleaseError::UnsupportedSchema);
        }
        if manifest.channel != Channel::Nightly
            || (version.major, version.minor, version.patch) != (0, 1, 0)
            || !version
                .pre
                .as_str()
                .strip_prefix("alpha.")
                .is_some_and(|number| number.parse::<u64>().is_ok_and(|number| number > 0))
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
        Ok(())
    }
}

/// This inventory binds producer claims to the signed release. Its contents do not
/// attest to a run having succeeded or to the evidence having been reviewed.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Inventory {
    schema_version: u32,
    images: Vec<Producer>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Producer {
    image_role: String,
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
    },
}

impl Inventory {
    fn validate(&self, manifest: &Manifest) -> Result<(), ReleaseError> {
        let mut roles = BTreeSet::new();
        if self.schema_version != 1
            || self.images.len() != manifest.images.len()
            || self.images.iter().any(|producer| {
                let evidence_valid = match &producer.evidence {
                    Evidence::Fixture {
                        build_metadata_sha256,
                    } => lower_hex(build_metadata_sha256, 64),
                    Evidence::Candidate {
                        provenance_sha256,
                        sbom_sha256,
                        scan_sha256,
                    } => [provenance_sha256, sbom_sha256, scan_sha256]
                        .iter()
                        .all(|digest| lower_hex(digest, 64)),
                };
                !roles.insert(&producer.image_role)
                    || !manifest
                        .images
                        .iter()
                        .any(|image| image.service == producer.image_role)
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

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
enum Condition {
    ServiceStarted,
    ServiceCompletedSuccessfully,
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
            if service.volumes.iter().any(|mount| {
                !self.volumes.contains_key(&mount.source)
                    || !mount.target.starts_with('/')
                    || mount.target == "/"
                    || mount
                        .target
                        .split('/')
                        .any(|part| matches!(part, "." | ".."))
            }) {
                return Err(ReleaseError::InvalidBundle("Compose volume mount"));
            }
            if service
                .depends_on
                .keys()
                .any(|name| name == &role.service || !self.services.contains_key(name))
            {
                return Err(ReleaseError::InvalidBundle("Compose dependency"));
            }
        }
        if self.volumes.keys().any(|name| !identifier(name)) {
            return Err(ReleaseError::InvalidBundle("Compose volume name"));
        }
        Ok(())
    }
}

impl VerifiedManifest {
    /// Validate release-owned inputs and return the validated Compose snapshot.
    /// This operation never invokes Compose or executes any bundled file.
    pub fn verify_alpha_bundle(
        &self,
        directory: &Path,
        client_version: &Version,
    ) -> Result<VerifiedAlphaBundle, ReleaseError> {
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

        let inventory: Inventory = serde_json::from_slice(&inventory)
            .map_err(|_| ReleaseError::InvalidBundle("inventory.json"))?;
        inventory.validate(manifest)?;
        let compose: Compose = serde_json::from_slice(&compose)
            .map_err(|_| ReleaseError::InvalidBundle("Compose JSON profile"))?;
        compose.validate(binding, manifest)?;

        // Emit only the model understood by this verifier, with no interpolation
        // markers (including markers encoded as JSON Unicode escapes on input).
        let snapshot = serde_json::to_vec_pretty(&compose)
            .map_err(|_| ReleaseError::InvalidBundle("Compose JSON profile"))?;
        if snapshot.contains(&b'$') {
            return Err(ReleaseError::InvalidBundle("Compose interpolation"));
        }
        Ok(VerifiedAlphaBundle {
            compose: snapshot,
            minimum_free_bytes: binding.minimum_free_bytes,
        })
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
