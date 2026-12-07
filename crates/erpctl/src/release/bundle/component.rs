use std::{
    collections::{BTreeMap, BTreeSet, VecDeque},
    path::Path,
};

use semver::Version;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

use super::{
    Architecture, Channel, Compose, FixtureBaseline, Inventory, Manifest, ReleaseError,
    VerifiedManifest,
};
use crate::release::{Migration, lower_hex};

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Compatibility {
    base_manifest_sha256: String,
    image_role: String,
    migration: Migration,
}

impl Compatibility {
    pub(super) fn validate(&self, schema: u32, manifest: &Manifest) -> Result<(), ReleaseError> {
        if schema != 2
            || !lower_hex(&self.base_manifest_sha256, 64)
            || !manifest
                .images
                .iter()
                .any(|image| image.service == self.image_role)
        {
            return Err(ReleaseError::InvalidBundle("development_override"));
        }
        Ok(())
    }
}

pub struct ComponentSelection<'a> {
    pub expected_base_sha256: &'a str,
    pub image_role: &'a str,
    pub digest: &'a str,
}

#[derive(Serialize)]
pub struct ComponentPlan {
    schema_version: u32,
    kind: PlanKind,
    architecture: Architecture,
    base_release: BaseRelease,
    candidate_manifest_sha256: String,
    candidate_review_sha256: String,
    selected_role: String,
    selected_digest: String,
    images: BTreeMap<String, ComponentImage>,
    overrides: BTreeMap<String, ComponentImage>,
    changed_images: Vec<String>,
    missing_images: Vec<String>,
    missing_images_scope: MissingImagesScope,
    recreate_services: BTreeSet<String>,
    affected_services: BTreeSet<String>,
}

#[derive(Serialize)]
#[serde(rename_all = "snake_case")]
enum PlanKind {
    DevelopmentOverride,
}

#[derive(Serialize)]
#[serde(rename_all = "snake_case")]
enum MissingImagesScope {
    BaseRelease,
}

#[derive(Serialize)]
struct BaseRelease {
    platform_version: Version,
    channel: Channel,
    manifest_sha256: String,
}

#[derive(Clone, PartialEq, Eq, Serialize)]
struct ComponentImage {
    reference: String,
    service_version: Version,
    source_repository: String,
    source_revision: String,
}

impl ComponentPlan {
    pub fn changed_image_count(&self) -> usize {
        self.changed_images.len()
    }

    pub(crate) fn sha256(&self, deployment_id: uuid::Uuid) -> Result<String, ReleaseError> {
        let bytes = serde_json::to_vec(&(deployment_id, self))
            .map_err(|_| ReleaseError::InvalidBundle("component plan encoding"))?;
        Ok(hex::encode(Sha256::digest(bytes)))
    }

    pub(crate) fn fixture_change(
        &self,
        fixture: &FixtureBaseline,
    ) -> Result<Option<(&str, &str, &str)>, ReleaseError> {
        let Some(service) = self.recreate_services.first() else {
            return Ok(None);
        };
        if self.recreate_services.len() != 1
            || self.affected_services != self.recreate_services
            || !fixture
                .services
                .get(service)
                .is_some_and(|binding| binding.selective_update)
        {
            return Err(ReleaseError::IncompatibleComponent(
                "fixture updates require one healthy leaf service with no writable mounts",
            ));
        }
        let reference = self
            .changed_images
            .first()
            .ok_or(ReleaseError::InvalidBundle("component image"))?;
        if !reference
            .split_once('/')
            .and_then(|(registry, _)| registry.strip_prefix("127.0.0.1:"))
            .is_some_and(|port| port.parse::<u16>().is_ok_and(|value| value != 0))
        {
            return Err(ReleaseError::IncompatibleComponent(
                "the changed fixture image must come from a disposable loopback registry",
            ));
        }
        Ok(Some((service, &self.selected_role, reference)))
    }

    /// The signed bundle still targets the immutable base; compare its selected
    /// image against the already authenticated and attested fixture revision.
    pub(crate) fn against_fixture_override(&mut self, current: &Self) -> Result<(), ReleaseError> {
        let incompatible = ReleaseError::IncompatibleComponent(
            "sequential fixture updates require a new digest for the same leaf role",
        );
        if self.selected_role != current.selected_role {
            return Err(incompatible);
        }
        let installed = current
            .images
            .get(&self.selected_role)
            .ok_or(ReleaseError::InvalidBundle("installed component image"))?;
        let candidate = self.changed_images.first().ok_or(incompatible)?;
        if candidate == &installed.reference {
            self.changed_images.clear();
            self.missing_images.clear();
            self.recreate_services.clear();
            self.affected_services.clear();
            self.images
                .insert(self.selected_role.clone(), installed.clone());
            self.overrides.clone_from(&current.overrides);
        } else if installed
            .reference
            .split_once('@')
            .map(|(_, digest)| digest)
            == Some(self.selected_digest.as_str())
        {
            return Err(ReleaseError::IncompatibleComponent(
                "the selected digest moved to another repository",
            ));
        }
        Ok(())
    }
}

impl VerifiedManifest {
    /// Compare authenticated alpha inputs without resolving operator secrets or accessing Docker.
    pub(crate) fn plan_component(
        &self,
        base_directory: &Path,
        candidate: &Self,
        candidate_directory: &Path,
        selection: &ComponentSelection<'_>,
        client_version: &Version,
    ) -> Result<ComponentPlan, ReleaseError> {
        use ReleaseError::{IncompatibleComponent, StaleComponentPlan};

        if !lower_hex(selection.expected_base_sha256, 64) {
            return Err(ReleaseError::InvalidDigest);
        }
        if self.digest != selection.expected_base_sha256 {
            return Err(StaleComponentPlan);
        }
        let base = self
            .manifest
            .alpha_bundle
            .as_ref()
            .ok_or(ReleaseError::BundleRequired)?;
        let target = candidate
            .manifest
            .alpha_bundle
            .as_ref()
            .ok_or(ReleaseError::BundleRequired)?;
        let compatibility = target
            .development_override
            .as_ref()
            .ok_or(IncompatibleComponent(
                "missing signed compatibility declaration",
            ))?;
        if base.development_override.is_some() {
            return Err(IncompatibleComponent(
                "the base must be a curated alpha release",
            ));
        }
        if compatibility.base_manifest_sha256 != self.digest {
            return Err(StaleComponentPlan);
        }
        if compatibility.image_role != selection.image_role
            || !candidate.manifest.images.iter().any(|image| {
                image.service == selection.image_role && image.digest == selection.digest
            })
        {
            return Err(IncompatibleComponent(
                "the role and digest must match the signed selection",
            ));
        }
        if !matches!(compatibility.migration, Migration::None)
            || !self.same_data_contracts(candidate)
        {
            return Err(IncompatibleComponent("migration or data contract change"));
        }

        let (base_model, base_inventory) = self.read_alpha_model(base_directory, client_version)?;
        let (mut candidate_model, candidate_inventory) =
            candidate.read_alpha_model(candidate_directory, client_version)?;
        let review = candidate_inventory
            .review_sha256
            .as_ref()
            .ok_or(IncompatibleComponent(
                "missing reviewed candidate inventory",
            ))?;
        let mut images = images_by_role(&self.manifest, &base_inventory)?;
        let mut proposed = images_by_role(&candidate.manifest, &candidate_inventory)?;
        let before = images
            .remove(selection.image_role)
            .ok_or(IncompatibleComponent(
                "the selected role is missing from the base",
            ))?;
        let after = proposed
            .remove(selection.image_role)
            .ok_or(IncompatibleComponent(
                "the selected role is missing from the candidate",
            ))?;
        if images != proposed {
            return Err(IncompatibleComponent(
                "other image roles or source versions changed",
            ));
        }
        let changed = before.reference != after.reference;
        if changed
            && before.reference.split_once('@').map(|(_, digest)| digest) == Some(selection.digest)
        {
            return Err(IncompatibleComponent(
                "the selected digest moved to another repository",
            ));
        }

        let bindings: BTreeMap<_, _> = base
            .services
            .iter()
            .map(|binding| (&binding.service, &binding.image_role))
            .collect();
        let target_bindings: BTreeMap<_, _> = target
            .services
            .iter()
            .map(|binding| (&binding.service, &binding.image_role))
            .collect();
        if target_bindings != bindings {
            return Err(IncompatibleComponent("Compose service roles changed"));
        }
        let mut recreate_services = BTreeSet::new();
        for (name, service) in &mut candidate_model.services {
            if bindings
                .get(name)
                .is_some_and(|role| role.as_str() == selection.image_role)
            {
                service.image.clone_from(&before.reference);
                if changed {
                    recreate_services.insert(name.clone());
                }
            }
        }
        if candidate_model.snapshot()? != base_model.snapshot()? {
            return Err(IncompatibleComponent(
                "Compose configuration or dependencies changed",
            ));
        }

        let affected_services = dependent_closure(&base_model, &recreate_services);
        let mut overrides = BTreeMap::new();
        let mut changed_images = Vec::new();
        let mut missing_images = Vec::new();
        let role = selection.image_role.to_owned();
        if changed {
            if !images
                .values()
                .any(|image| image.reference == after.reference)
            {
                missing_images.push(after.reference.clone());
            }
            changed_images.push(after.reference.clone());
            overrides.insert(role.clone(), after.clone());
        }
        images.insert(role.clone(), if changed { after } else { before });

        Ok(ComponentPlan {
            schema_version: 1,
            kind: PlanKind::DevelopmentOverride,
            architecture: Architecture::Amd64,
            base_release: BaseRelease {
                platform_version: self.manifest.platform_version.clone(),
                channel: self.manifest.channel,
                manifest_sha256: self.digest.clone(),
            },
            candidate_manifest_sha256: candidate.digest.clone(),
            candidate_review_sha256: review.clone(),
            selected_role: role,
            selected_digest: selection.digest.to_owned(),
            images,
            overrides,
            changed_images,
            missing_images,
            missing_images_scope: MissingImagesScope::BaseRelease,
            recreate_services,
            affected_services,
        })
    }
}

fn dependent_closure(model: &Compose, changed: &BTreeSet<String>) -> BTreeSet<String> {
    let mut dependents = BTreeMap::<_, Vec<_>>::new();
    for (name, service) in &model.services {
        for dependency in service.depends_on.keys() {
            dependents.entry(dependency).or_default().push(name);
        }
    }
    let mut affected = changed.clone();
    let mut pending = VecDeque::from_iter(changed.iter());
    while let Some(service) = pending.pop_front() {
        for &dependent in dependents.get(service).into_iter().flatten() {
            if affected.insert(dependent.clone()) {
                pending.push_back(dependent);
            }
        }
    }
    affected
}

fn images_by_role(
    manifest: &Manifest,
    inventory: &Inventory,
) -> Result<BTreeMap<String, ComponentImage>, ReleaseError> {
    let producers: BTreeMap<_, _> = inventory
        .images
        .iter()
        .map(|producer| (&producer.image_role, producer))
        .collect();
    manifest
        .images
        .iter()
        .map(|image| {
            let producer = producers
                .get(&image.service)
                .ok_or(ReleaseError::InvalidBundle("inventory image role"))?;
            Ok((
                image.service.clone(),
                ComponentImage {
                    reference: format!("{}@{}", image.repository, image.digest),
                    service_version: image.service_version.clone(),
                    source_repository: producer.source_repository.clone(),
                    source_revision: producer.source_revision.clone(),
                },
            ))
        })
        .collect()
}
