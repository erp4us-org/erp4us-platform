use std::{collections::BTreeMap, path::Path};

use semver::Version;
use serde::Deserialize;
use time::{Duration, OffsetDateTime, UtcOffset, format_description::well_known::Rfc3339};

use super::{ReleaseError, VerifiedAlphaBundle, VerifiedManifest, lower_hex};

const PROFILE: &str = "restricted-development-alpha";
const INVALID: ReleaseError = ReleaseError::InvalidBundle(PROFILE);
const ROLES: [&str; 11] = [
    "article-delivery",
    "diagnostics",
    "inventory",
    "manufacturing",
    "master-data",
    "mongo",
    "nats",
    "preview-identity",
    "procurement",
    "sales",
    "workspace-ui",
];

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Review {
    profile: String,
    #[serde(deserialize_with = "super::unique_map")]
    stores: BTreeMap<String, StoreRisk>,
    reviewed_at: String,
    compose_sha256: String,
    rehearsal_sha256: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct StoreRisk {
    image: String,
    scan_sha256: String,
    expires_at: String,
    remediation: String,
}

impl VerifiedManifest {
    /// Validate a signed local-rehearsal bundle. The ordinary bundle verifier
    /// and lifecycle operations only accept their existing inventory formats.
    pub fn configure_restricted_development_alpha(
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
        if !self.is_restricted_development_alpha() {
            return Err(INVALID);
        }
        let (mut compose, inventory) = self.read_alpha_inputs(directory, client_version)?;
        let review: Review = serde_json::from_slice(&inventory).map_err(|_| INVALID)?;
        let images = &self.manifest.images;
        let now = OffsetDateTime::now_utc();
        let reviewed_at =
            OffsetDateTime::parse(&review.reviewed_at, &Rfc3339).map_err(|_| INVALID)?;
        if review.profile != PROFILE
            || !lower_hex(&review.rehearsal_sha256, 64)
            || review.compose_sha256 != binding.compose_sha256
            || reviewed_at.offset() != UtcOffset::UTC
            || reviewed_at > now
            || review.stores.len() != 2
            || images.len() != ROLES.len()
            || images
                .iter()
                .any(|image| !ROLES.contains(&image.service.as_str()))
        {
            return Err(INVALID);
        }
        for role in ["mongo", "nats"] {
            let risk = review.stores.get(role).ok_or(INVALID)?;
            let store = images
                .iter()
                .find(|image| image.service == role)
                .ok_or(INVALID)?;
            let expires_at =
                OffsetDateTime::parse(&risk.expires_at, &Rfc3339).map_err(|_| INVALID)?;
            if expires_at.offset() != UtcOffset::UTC
                || expires_at <= now
                || expires_at - reviewed_at > Duration::days(7)
                || !lower_hex(&risk.scan_sha256, 64)
                || store.repository != format!("docker.io/library/{role}")
                || risk.image != format!("{}@{}", store.repository, store.digest)
                || !risk
                    .remediation
                    .starts_with("https://github.com/erp4us-org/")
                || !risk
                    .remediation
                    .split_once("/issues/")
                    .is_some_and(|(_, number)| number.parse::<u64>().is_ok_and(|number| number > 0))
            {
                return Err(INVALID);
            }
        }
        for (name, service) in &compose.services {
            let expected = match name.as_str() {
                "workspace-ui" => Some((8080, "4200")),
                "preview-identity" => Some((8443, "9443")),
                _ => None,
            };
            if service.ports.len() != usize::from(expected.is_some())
                || service.ports.iter().any(|port| {
                    port.host_ip != "127.0.0.1"
                        || Some((port.target, port.published.as_str())) != expected
                        || !binding
                            .services
                            .iter()
                            .any(|entry| entry.service == *name && entry.image_role == *name)
                })
            {
                return Err(INVALID);
            }
        }
        if !["workspace-ui", "preview-identity"]
            .iter()
            .all(|service| compose.services.contains_key(*service))
        {
            return Err(INVALID);
        }
        compose.configure(operator_config)?;
        Ok(VerifiedAlphaBundle {
            compose: compose.snapshot()?,
            minimum_free_bytes: binding.minimum_free_bytes,
        })
    }
}
