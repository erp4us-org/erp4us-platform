use std::{collections::BTreeMap, path::Path};

use semver::Version;
use serde::Deserialize;
use time::{Duration, OffsetDateTime, UtcOffset, format_description::well_known::Rfc3339};

use super::{
    BundleProfile, DOCUMENT_LIMIT, ReleaseError, VerifiedAlphaBundle, VerifiedManifest, lower_hex,
    read_bound,
};

const PROFILE: &str = "restricted-development-alpha";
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
    #[serde(default)]
    access_review_sha256: Option<String>,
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
        self.configure_rehearsal(
            directory,
            client_version,
            operator_config,
            BundleProfile::RestrictedDevelopmentAlpha,
        )
    }

    /// Validate a separately reviewed, isolated synthetic HTTPS domain bundle.
    pub fn configure_domain_alpha(
        &self,
        directory: &Path,
        client_version: &Version,
        operator_config: Option<&Path>,
        private_install: bool,
    ) -> Result<VerifiedAlphaBundle, ReleaseError> {
        self.configure_rehearsal(
            directory,
            client_version,
            operator_config,
            if private_install {
                BundleProfile::DomainAlphaPrivate
            } else {
                BundleProfile::DomainAlphaRehearsal
            },
        )
    }

    fn configure_rehearsal(
        &self,
        directory: &Path,
        client_version: &Version,
        operator_config: Option<&Path>,
        profile: BundleProfile,
    ) -> Result<VerifiedAlphaBundle, ReleaseError> {
        let profile_name = match profile {
            BundleProfile::RestrictedDevelopmentAlpha => PROFILE,
            BundleProfile::DomainAlphaRehearsal => "domain-alpha-rehearsal",
            BundleProfile::DomainAlphaPrivate => "domain-alpha-private",
        };
        let invalid = || ReleaseError::InvalidBundle(profile_name);
        let binding = self
            .manifest
            .alpha_bundle
            .as_ref()
            .ok_or(ReleaseError::BundleRequired)?;
        if binding.profile != Some(profile) {
            return Err(invalid());
        }
        let (mut compose, inventory) = self.read_alpha_inputs(directory, client_version)?;
        let review: Review = serde_json::from_slice(&inventory).map_err(|_| invalid())?;
        match (profile, review.access_review_sha256.as_deref()) {
            (BundleProfile::DomainAlphaPrivate, Some(pin)) if lower_hex(pin, 64) => {
                read_bound(directory, "access-review.md", pin, DOCUMENT_LIMIT)?;
            }
            (BundleProfile::DomainAlphaPrivate, _) | (_, Some(_)) => return Err(invalid()),
            (_, None) => {}
        }
        let images = &self.manifest.images;
        let now = OffsetDateTime::now_utc();
        let reviewed_at =
            OffsetDateTime::parse(&review.reviewed_at, &Rfc3339).map_err(|_| invalid())?;
        if review.profile != profile_name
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
            return Err(invalid());
        }
        for role in ["mongo", "nats"] {
            let risk = review.stores.get(role).ok_or_else(invalid)?;
            let store = images
                .iter()
                .find(|image| image.service == role)
                .ok_or_else(invalid)?;
            let expires_at =
                OffsetDateTime::parse(&risk.expires_at, &Rfc3339).map_err(|_| invalid())?;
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
                return Err(invalid());
            }
        }
        let ingress: &[(&str, u16, &str, &str)] = match profile {
            BundleProfile::RestrictedDevelopmentAlpha => &[
                ("workspace-ui", 8080, "4200", "workspace-ui"),
                ("preview-identity", 8443, "9443", "preview-identity"),
            ],
            BundleProfile::DomainAlphaRehearsal | BundleProfile::DomainAlphaPrivate => {
                &[("domain-edge", 8443, "443", "workspace-ui")]
            }
        };
        for (name, service) in &compose.services {
            let expected = ingress.iter().find(|(service, ..)| service == name);
            if service.ports.len() != usize::from(expected.is_some())
                || service.ports.iter().any(|port| {
                    port.host_ip != "127.0.0.1"
                        || !expected.is_some_and(|(_, target, published, role)| {
                            port.target == *target
                                && port.published == *published
                                && binding.services.iter().any(|entry| {
                                    entry.service == *name && entry.image_role == *role
                                })
                        })
                })
            {
                return Err(invalid());
            }
        }
        if !["workspace-ui", "preview-identity"]
            .into_iter()
            .chain(ingress.iter().map(|(name, ..)| *name))
            .all(|service| compose.services.contains_key(service))
        {
            return Err(invalid());
        }
        compose.configure(operator_config)?;
        Ok(VerifiedAlphaBundle {
            compose: compose.snapshot()?,
            minimum_free_bytes: binding.minimum_free_bytes,
        })
    }
}
