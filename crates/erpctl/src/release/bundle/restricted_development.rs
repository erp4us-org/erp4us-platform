use std::{collections::BTreeMap, path::Path};

use semver::Version;
use serde::Deserialize;
use serde_json::{Map, Value};
use time::{Duration, OffsetDateTime, UtcOffset, format_description::well_known::Rfc3339};

use super::{
    BundleProfile, DOCUMENT_LIMIT, ReleaseError, VerifiedAlphaBundle, VerifiedManifest, lower_hex,
    read_bound,
};
use crate::release::Manifest;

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
    #[serde(default)]
    edge_port: Option<u16>,
    #[serde(default)]
    edge_sha256: Option<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct StoreRisk {
    image: String,
    scan_sha256: String,
    expires_at: String,
    remediation: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Alpha3Access {
    scope: String,
    decision: String,
    origins: Alpha3Origins,
    edge_port: u16,
    created_at: String,
    expires_at: String,
    stop_owner: String,
    private_access: String,
    #[serde(deserialize_with = "super::unique_map")]
    store_reachability: BTreeMap<String, Reachability>,
    candidate_sha256: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Alpha3Origins {
    workspace: String,
    identity: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Reachability {
    scan_sha256: String,
    disposition: String,
    reachability: String,
}

#[derive(Deserialize)]
struct FrozenPins {
    platform_version: Version,
    #[serde(deserialize_with = "super::unique_map")]
    published: BTreeMap<String, PublishedPin>,
}

#[derive(Deserialize)]
struct PublishedPin {
    manifest: String,
}

#[derive(Deserialize)]
struct CorrectedPins {
    platform_version: Version,
    preview_identity: PublishedPin,
    demo_principal_sha256: String,
}

fn verify_alpha3(
    directory: &Path,
    review: &Review,
    inventory: &[u8],
    manifest: &Manifest,
) -> Result<u16, ReleaseError> {
    let invalid = || ReleaseError::InvalidBundle("Alpha.3 candidate review");
    let (Some(port), Some(edge), Some(access)) = (
        review.edge_port,
        review.edge_sha256.as_deref(),
        review.access_review_sha256.as_deref(),
    ) else {
        return Err(invalid());
    };
    if port == 0 || !lower_hex(edge, 64) || !lower_hex(access, 64) {
        return Err(invalid());
    }
    let access_bytes = read_bound(directory, "access-review.json", access, DOCUMENT_LIMIT)?;
    let access: Alpha3Access = serde_json::from_slice(&access_bytes).map_err(|_| invalid())?;
    let dns_origin = |origin: &str| {
        let Some(host) = origin.strip_prefix("https://") else {
            return false;
        };
        let Some((_, tld)) = host.rsplit_once('.') else {
            return false;
        };
        host.len() <= 253
            && tld.starts_with(|c: char| c.is_ascii_lowercase())
            && !matches!(tld, "localhost" | "local")
            && host.split('.').all(|label| {
                !label.is_empty()
                    && label.len() <= 63
                    && !label.starts_with('-')
                    && !label.ends_with('-')
                    && label
                        .bytes()
                        .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
            })
    };
    if access.scope != "scoped-reads-read-only-admin-sales-draft"
        || access.decision != "approved-private"
        || access.edge_port != port
        || access.origins.workspace == access.origins.identity
        || !dns_origin(&access.origins.workspace)
        || !dns_origin(&access.origins.identity)
        || access.stop_owner.trim().is_empty()
        || access.private_access.trim().is_empty()
        || access.created_at != manifest.created_at
        || access.store_reachability.len() != 2
        || review.stores.iter().any(|(role, risk)| {
            access.expires_at != risk.expires_at
                || !access.store_reachability.get(role).is_some_and(|decision| {
                    decision.scan_sha256 == risk.scan_sha256
                        && decision.disposition == "accept-restricted-reachability"
                        && !decision.reachability.trim().is_empty()
                })
        })
        || !lower_hex(&access.candidate_sha256, 64)
    {
        return Err(invalid());
    }
    let mut pins: FrozenPins = serde_json::from_str(include_str!(
        "../../../../../infrastructure/alpha/alpha3-intake-169.json"
    ))
    .map_err(|_| invalid())?;
    let corrected: CorrectedPins = serde_json::from_str(include_str!(
        "../../../../../infrastructure/alpha/alpha3-intake-195.json"
    ))
    .map_err(|_| invalid())?;
    let corrected_principal = if manifest.platform_version == corrected.platform_version {
        *pins
            .published
            .get_mut("preview-identity")
            .ok_or_else(invalid)? = corrected.preview_identity;
        Some(corrected.demo_principal_sha256)
    } else if manifest.platform_version == pins.platform_version {
        None
    } else {
        return Err(invalid());
    };
    for (role, pin) in pins.published {
        let package = match role.as_str() {
            "preview-identity" => "preview-keycloak".into(),
            "workspace-ui" => role.clone(),
            _ => format!("erp4us-runtime-{role}"),
        };
        if !manifest.images.iter().any(|image| {
            image.service == role
                && image.repository == format!("ghcr.io/erp4us-org/{package}")
                && image.digest == pin.manifest
        }) {
            return Err(invalid());
        }
    }
    read_bound(directory, "edge.conf", edge, DOCUMENT_LIMIT)?;
    let rehearsal = read_bound(
        directory,
        "rehearsal.json",
        &review.rehearsal_sha256,
        DOCUMENT_LIMIT,
    )?;
    if let Some(principal) = corrected_principal {
        let rehearsal: Value = serde_json::from_slice(&rehearsal).map_err(|_| invalid())?;
        if rehearsal["identity"]["demo_principal_sha256"].as_str() != Some(&principal) {
            return Err(invalid());
        }
        read_bound(
            directory,
            "multi-company-demo-principal.json",
            &principal,
            DOCUMENT_LIMIT,
        )?;
    }
    let proposal: Value = serde_json::from_slice(&read_bound(
        directory,
        "proposal.json",
        &access.candidate_sha256,
        DOCUMENT_LIMIT,
    )?)
    .map_err(|_| invalid())?;
    let mut access_fields: Map<String, Value> =
        serde_json::from_slice(&access_bytes).map_err(|_| invalid())?;
    access_fields.remove("decision");
    access_fields.remove("candidate_sha256");
    let mut reviewed_inventory: Map<String, Value> =
        serde_json::from_slice(inventory).map_err(|_| invalid())?;
    reviewed_inventory.remove("access_review_sha256");
    let mut reviewed_manifest = serde_json::to_value(manifest).map_err(|_| invalid())?;
    let mut proposal_manifest = proposal.get("manifest").cloned().ok_or_else(invalid)?;
    // The final inventory hash additionally commits to the approval itself.
    for document in [&mut reviewed_manifest, &mut proposal_manifest] {
        document
            .get_mut("alpha_bundle")
            .and_then(Value::as_object_mut)
            .ok_or_else(invalid)?
            .remove("inventory_sha256");
    }
    if reviewed_manifest != proposal_manifest
        || proposal.get("inventory") != Some(&reviewed_inventory.into())
        || proposal.get("access") != Some(&access_fields.into())
    {
        return Err(invalid());
    }
    Ok(port)
}

impl VerifiedManifest {
    /// Validate the frozen, scoped Alpha.3 candidate after private signature verification.
    pub fn configure_alpha3_private(
        &self,
        directory: &Path,
        client_version: &Version,
        operator_config: Option<&Path>,
    ) -> Result<VerifiedAlphaBundle, ReleaseError> {
        self.configure_rehearsal(
            directory,
            client_version,
            operator_config,
            BundleProfile::Alpha3RestrictedPrivate,
        )
    }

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
            BundleProfile::Alpha3RestrictedPrivate => "alpha3-restricted-private",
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
        let alpha3_port = if profile == BundleProfile::Alpha3RestrictedPrivate {
            Some(verify_alpha3(directory, &review, &inventory, &self.manifest)?.to_string())
        } else {
            if review.edge_port.is_some() || review.edge_sha256.is_some() {
                return Err(invalid());
            }
            None
        };
        match (profile, review.access_review_sha256.as_deref()) {
            (BundleProfile::Alpha3RestrictedPrivate, _) => {}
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
            BundleProfile::Alpha3RestrictedPrivate => &[(
                "domain-edge",
                8443,
                alpha3_port.as_deref().ok_or_else(invalid)?,
                "workspace-ui",
            )],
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
