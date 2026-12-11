//! Approve and apply fixture overrides against the observed deployment.

use std::{
    fs::{self, File},
    path::{Path, PathBuf},
    process::Stdio,
    thread::sleep,
    time::{Duration, Instant},
};

use super::{
    BASELINE, BaselineError, INTENT, Identities, Inputs, Installed, Intent, LOCAL_HOST,
    OverrideApproval, PreviousOverride, Project, SNAPSHOT, daemon_id, decode, docker, encode,
    full_id, inspect_fixture_image, local_docker, lock_operations, put_fixed, read_private,
    valid_project,
};
use crate::{
    compose::{InstallError, run_command_with_io, update::persist_state},
    config::{DeploymentConfig, Profile},
    release::{
        Channel, ComponentPlan, ComponentSelection, FixtureBaseline, ReleaseError, VerifiedManifest,
    },
};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

pub(in crate::compose) const JOURNAL: &str = "alpha.component.incomplete.json";
const READY_TIMEOUT: Duration = Duration::from_secs(12);
pub const MAX_OVERRIDES: usize = 2;

pub struct ComponentInputs<'a> {
    pub base: Inputs<'a>,
    pub candidate: &'a VerifiedManifest,
    pub candidate_bundle: &'a Path,
    pub selection: ComponentSelection<'a>,
    pub prior: &'a [(VerifiedManifest, &'a Path)],
}

#[derive(Clone, Copy)]
pub enum Action<'a> {
    Plan,
    Apply(&'a str),
    Recover(&'a str),
}

#[derive(Serialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Outcome {
    Plan {
        plan_sha256: String,
        plan: Box<ComponentPlan>,
        observed: Box<Installed>,
        pull_required: bool,
        compose_version: String,
        effective_compose_sha256: String,
    },
    NoChange,
    Applied,
    Recovered,
}

#[derive(Deserialize, PartialEq, Eq, Serialize)]
struct Resources {
    network_id: String,
    volumes: Identities,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Journal {
    plan_sha256: String,
    before: Installed,
    resources: Resources,
}

struct VerifiedRevision {
    service: String,
    snapshot: PathBuf,
    plan: ComponentPlan,
}

struct Runtime<'a> {
    project: Project<'a>,
    original: Project<'a>,
    overridden_service: Option<&'a str>,
    fixture: FixtureBaseline,
    base: Intent,
    compose_version: String,
}

struct Change<'a> {
    service: &'a str,
    role: &'a str,
    reference: &'a str,
    candidate_manifest_sha256: &'a str,
    snapshot: Vec<u8>,
    snapshot_sha256: String,
}

pub(super) fn ensure_no_recovery(root: &Path) -> Result<(), BaselineError> {
    if read_private(&root.join(JOURNAL))?.is_some() {
        return Err(BaselineError::RecoveryRequired);
    }
    Ok(())
}

pub fn execute(
    root: &Path,
    inputs: ComponentInputs<'_>,
    action: Action<'_>,
) -> Result<Outcome, BaselineError> {
    let root = DeploymentConfig::normalize_root(root).map_err(|_| InstallError::UnsafeInput)?;
    let lock = lock_operations(&root)?;
    let config = DeploymentConfig::load(&root).map_err(|_| BaselineError::InvalidTarget)?;
    let base = &inputs.base;
    if config.profile() != Profile::Development
        || config.channel() != Channel::Nightly
        || !valid_project(base.project)
    {
        return Err(BaselineError::InvalidTarget);
    }
    if !matches!(action, Action::Recover(_)) {
        ensure_no_recovery(&root)?;
    }
    if let Some(path) = base.operator_config
        && read_private(path)?.is_none()
    {
        return Err(InstallError::UnsafeInput.into());
    }
    let mut fixture =
        base.manifest
            .fixture_baseline(base.bundle, base.client_version, base.operator_config)?;
    let intent = Intent::new(&config, base, &fixture)?;
    let base_snapshot = root.join(SNAPSHOT);
    if read_private(&root.join(INTENT))?.as_deref() != Some(&encode(&intent)?)
        || read_private(&base_snapshot)?.as_deref() != Some(&fixture.snapshot)
    {
        return Err(BaselineError::Conflict);
    }
    let installed: Installed = read_state(&root, BASELINE)?.ok_or(BaselineError::Conflict)?;
    let journal: Option<Journal> = match action {
        Action::Recover(_) => Some(read_state(&root, JOURNAL)?.ok_or(BaselineError::NoRecovery)?),
        _ => None,
    };
    let before = journal
        .as_ref()
        .map_or(&installed, |journal| &journal.before);
    let revision = verify_revision(&root, &inputs, &fixture, &intent, before)?;
    let original = Project {
        root: &root,
        name: base.project,
        snapshot: &base_snapshot,
    };

    let mut plan = base.plan(inputs.candidate, inputs.candidate_bundle, &inputs.selection)?;
    if let Some(revision) = &revision {
        plan.against_fixture_override(&revision.plan)?;
    }
    let change = Change::from_plan(&plan, &fixture, inputs.candidate)?;
    if change.is_some() && inputs.prior.len() == MAX_OVERRIDES {
        return Err(ReleaseError::IncompatibleComponent("fixture override history is full").into());
    }
    fixture.images.clone_from(&before.baseline.images);
    let runtime = Runtime {
        project: Project {
            snapshot: revision
                .as_ref()
                .map_or(&base_snapshot, |state| &state.snapshot),
            ..original
        },
        original,
        overridden_service: revision.as_ref().map(|state| state.service.as_str()),
        base: intent,
        fixture,
        compose_version: docker(&["compose", "version", "--short"])?,
    };
    if let (Action::Recover(expected), Some(journal)) = (action, journal) {
        let change = change.as_ref().ok_or(ReleaseError::StaleComponentPlan)?;
        if journal.plan_sha256 != expected
            || runtime.approval(&plan, Some(change), &journal.before, &journal.resources)?
                != expected
        {
            return Err(ReleaseError::StaleComponentPlan.into());
        }
        runtime
            .recover(change, &journal, &installed, &lock)
            .map_err(|_| BaselineError::RecoveryRequired)?;
        return Ok(Outcome::Recovered);
    }

    let resources = runtime.resources()?;
    runtime.verify_revision(&installed, &resources)?;
    let plan_sha256 = runtime.approval(&plan, change.as_ref(), &installed, &resources)?;
    match action {
        Action::Plan => {
            let pull_required = match &change {
                Some(change) => !image_cached(change.reference)?,
                None => false,
            };
            let effective_compose_sha256 = match change {
                Some(change) => change.snapshot_sha256,
                None => installed.baseline.compose_sha256.clone(),
            };
            Ok(Outcome::Plan {
                plan_sha256,
                plan: Box::new(plan),
                observed: Box::new(installed),
                pull_required,
                compose_version: runtime.compose_version,
                effective_compose_sha256,
            })
        }
        Action::Apply(expected) => {
            if expected != plan_sha256 {
                return Err(ReleaseError::StaleComponentPlan.into());
            }
            let Some(change) = change else {
                return Ok(Outcome::NoChange);
            };
            runtime.apply(
                &change,
                Journal {
                    plan_sha256,
                    before: installed,
                    resources,
                },
                &lock,
            )
        }
        Action::Recover(_) => Err(BaselineError::NoRecovery),
    }
}

impl Inputs<'_> {
    fn plan(
        &self,
        candidate: &VerifiedManifest,
        bundle: &Path,
        selection: &ComponentSelection<'_>,
    ) -> Result<ComponentPlan, ReleaseError> {
        self.manifest.plan_component(
            self.bundle,
            candidate,
            bundle,
            selection,
            self.client_version,
        )
    }
}

fn verify_revision(
    root: &Path,
    inputs: &ComponentInputs<'_>,
    fixture: &FixtureBaseline,
    base: &Intent,
    installed: &Installed,
) -> Result<Option<VerifiedRevision>, BaselineError> {
    let Some(approval) = &installed.override_approval else {
        if installed.baseline != *base
            || installed.override_revision != 0
            || installed.previous_override.is_some()
            || !inputs.prior.is_empty()
        {
            return Err(BaselineError::Conflict);
        }
        return Ok(None);
    };
    let (role, current) = installed
        .baseline
        .overrides
        .first_key_value()
        .filter(|_| installed.baseline.overrides.len() == 1)
        .ok_or(BaselineError::Conflict)?;
    let mut history = Vec::new();
    if let Some(previous) = &installed.previous_override {
        history.push((&previous.reference, &previous.approval));
    }
    history.push((current, approval));
    // Older clients omitted the revision field for their single override.
    if history.len() != inputs.prior.len()
        || installed.override_revision.max(1) as usize != history.len()
    {
        return Err(BaselineError::Conflict);
    }
    let mut revision: Option<VerifiedRevision> = None;
    for ((reference, approval), (manifest, bundle)) in history.into_iter().zip(inputs.prior) {
        let (_, digest) = reference.split_once('@').ok_or(BaselineError::Conflict)?;
        if approval.candidate_manifest_sha256 != manifest.manifest_sha256()
            || !full_id(&approval.plan_sha256)
        {
            return Err(BaselineError::Conflict);
        }
        let mut plan = inputs.base.plan(
            manifest,
            bundle,
            &ComponentSelection {
                expected_base_sha256: inputs.selection.expected_base_sha256,
                image_role: role,
                digest,
            },
        )?;
        if let Some(previous) = &revision {
            plan.against_fixture_override(&previous.plan)?;
        }
        let change = Change::from_plan(&plan, fixture, manifest)?
            .filter(|change| change.reference == reference)
            .ok_or(BaselineError::Conflict)?;
        let snapshot = root.join(change.file_name());
        if read_private(&snapshot)?.as_deref() != Some(&change.snapshot)
            || (reference == current && installed.baseline != change.effective(base))
        {
            return Err(BaselineError::Conflict);
        }
        revision = Some(VerifiedRevision {
            service: change.service.to_owned(),
            snapshot,
            plan,
        });
    }
    Ok(revision)
}

impl Runtime<'_> {
    fn approval(
        &self,
        plan: &ComponentPlan,
        change: Option<&Change<'_>>,
        installed: &Installed,
        resources: &Resources,
    ) -> Result<String, BaselineError> {
        Ok(sha256(&encode(&(
            "alpha-fixture-component-v1",
            self.project.root,
            &self.compose_version,
            plan,
            installed,
            resources,
            change.map(|change| &change.snapshot_sha256),
        ))?))
    }

    fn network_name(&self) -> String {
        format!("{}_default", self.project.name)
    }

    fn resources(&self) -> Result<Resources, BaselineError> {
        let (id, driver, scope, project, name): (String, String, String, String, String) = decode(
            &docker(&[
                "network",
                "inspect",
                "--format",
                r#"[{{json .Id}},{{json .Driver}},{{json .Scope}},{{json (index .Labels "com.docker.compose.project")}},{{json (index .Labels "com.docker.compose.network")}}]"#,
                &self.network_name(),
            ])?,
        )?;
        if !full_id(&id)
            || driver != "bridge"
            || scope != "local"
            || project != self.project.name
            || name != "default"
        {
            return Err(BaselineError::RuntimeMismatch);
        }
        let volumes = self
            .fixture
            .volumes
            .iter()
            .map(|name| Ok((name.clone(), self.project.check_volume(name)?)))
            .collect::<Result<_, BaselineError>>()?;
        Ok(Resources {
            network_id: id,
            volumes,
        })
    }

    fn check_boundary(&self, resources: &Resources) -> Result<(), BaselineError> {
        if self.resources()? != *resources || daemon_id()? != self.base.daemon_id {
            return Err(BaselineError::Conflict);
        }
        Ok(())
    }

    fn verify_revision(
        &self,
        installed: &Installed,
        resources: &Resources,
    ) -> Result<(), BaselineError> {
        let model = self
            .overridden_service
            .map(|service| (service, &self.project));
        let (containers, image_ids) = self.original.observe(&self.fixture, model)?;
        if containers != installed.containers || image_ids != installed.image_ids {
            return Err(BaselineError::Conflict);
        }
        let observed = self.project.containers()?;
        if observed.len() != containers.len()
            || observed.iter().any(|(name, current)| {
                containers.get(name) != Some(&current.id)
                    || !self.matches_network(&current.container, resources)
            })
        {
            return Err(BaselineError::RuntimeMismatch);
        }
        self.check_boundary(resources)
    }

    fn matches_network(&self, container: &super::Container, resources: &Resources) -> bool {
        container.status == "exited"
            || (container.networks.len() == 1
                && container
                    .networks
                    .get(&self.network_name())
                    .is_some_and(|network| network.id == resources.network_id))
    }

    /// Validate every unrelated service against the journal before touching the selected service.
    fn inspect_selected(
        &self,
        change: &Change<'_>,
        journal: &Journal,
    ) -> Result<Option<super::ObservedContainer>, BaselineError> {
        let mut observed = self.project.containers()?;
        let selected = observed.remove(change.service);
        let hashes = self.original.model_hashes()?;
        if observed.len() + 1 != self.fixture.services.len()
            || hashes.len() != self.fixture.services.len()
        {
            return Err(BaselineError::RuntimeMismatch);
        }
        for (name, entry) in observed {
            let service = self
                .fixture
                .services
                .get(&name)
                .ok_or(BaselineError::RuntimeMismatch)?;
            let container = entry.container;
            if journal.before.containers.get(&name) != Some(&entry.id)
                || !self.original.matches_model(&container, &hashes)
                || self.fixture.images.get(&service.role) != Some(&container.reference)
                || journal.before.image_ids.get(&service.role) != Some(&container.image_id)
                || !container.matches_state(&service.expected_state)
                || !self
                    .project
                    .matches_mounts(&container.mounts, &service.mounts)
                || !self.matches_network(&container, &journal.resources)
            {
                return Err(BaselineError::RuntimeMismatch);
            }
        }
        if let Some(entry) = &selected {
            let service = self
                .fixture
                .services
                .get(change.service)
                .ok_or(BaselineError::RuntimeMismatch)?;
            if !self
                .project
                .matches_mounts(&entry.container.mounts, &service.mounts)
                || !self.matches_network(&entry.container, &journal.resources)
            {
                return Err(BaselineError::RuntimeMismatch);
            }
        }
        self.check_boundary(&journal.resources)?;
        Ok(selected)
    }

    fn apply(
        &self,
        change: &Change<'_>,
        journal: Journal,
        lock: &File,
    ) -> Result<Outcome, BaselineError> {
        let root = self.project.root;
        // A recovery must be possible with --pull never, even if the registry is gone.
        self.previous_image(change, &journal)?;
        let cached = image_cached(change.reference)?;
        if cached {
            inspect_fixture_image(change.reference, true)?;
        }
        put_fixed(root, JOURNAL, &encode(&journal)?)?;
        let result = self.stage(change, &journal, cached, lock);
        let (image_id, file_name) = match result {
            Ok(staged) => staged,
            Err(error) => {
                // Staging has no container side effects. Clear intent only if the
                // entire original runtime is still verified.
                self.verify_revision(&journal.before, &journal.resources)
                    .and_then(|()| self.clear_journal())
                    .map_err(|_| BaselineError::RecoveryRequired)?;
                return Err(error);
            }
        };
        let path = root.join(file_name);
        let target = Project {
            snapshot: &path,
            ..self.project
        };
        let hashes = target
            .model_hashes()
            .map_err(|_| BaselineError::RecoveryRequired)?;
        self.verify_revision(&journal.before, &journal.resources)
            .map_err(|_| BaselineError::RecoveryRequired)?;

        if recreate(&target, change.service, lock)?
            && let Ok(id) = self.wait_selected(
                change,
                &journal,
                &target,
                &hashes,
                change.reference,
                &image_id,
            )
        {
            let mut effective = change.committed(&self.base, &journal)?;
            effective.containers.insert(change.service.to_owned(), id);
            effective.image_ids.insert(change.role.to_owned(), image_id);
            return self.finish(&effective, Outcome::Applied);
        }
        self.recover(change, &journal, &journal.before, lock)
            .map_err(|_| BaselineError::RecoveryRequired)?;
        Err(BaselineError::RolledBack)
    }

    fn stage(
        &self,
        change: &Change<'_>,
        journal: &Journal,
        cached: bool,
        lock: &File,
    ) -> Result<(String, String), BaselineError> {
        self.check_boundary(&journal.resources)?;
        if !cached {
            let config = tempfile::tempdir().map_err(InstallError::from)?;
            let mut command = local_docker();
            command.arg("--config").arg(config.path()).args([
                "--host",
                LOCAL_HOST,
                "image",
                "pull",
                "--platform",
                "linux/amd64",
                change.reference,
            ]);
            if run_command_with_io(
                command,
                Duration::from_secs(120),
                lock.try_clone().map_err(InstallError::from)?.into(),
                Stdio::null(),
            )
            .map_err(InstallError::from)?
                != Some(true)
            {
                return Err(InstallError::Compose("pull the selected fixture digest").into());
            }
        }
        let image_id = inspect_fixture_image(change.reference, true)?;
        let file_name = change.file_name();
        put_fixed(self.project.root, &file_name, &change.snapshot)?;
        Ok((image_id, file_name))
    }

    fn previous_image<'a>(
        &self,
        change: &Change<'_>,
        journal: &'a Journal,
    ) -> Result<(&'a str, String), BaselineError> {
        let previous = journal
            .before
            .baseline
            .images
            .get(change.role)
            .ok_or(BaselineError::Conflict)?;
        let image_id = inspect_fixture_image(previous, true)?;
        if journal.before.image_ids.get(change.role) != Some(&image_id) {
            return Err(BaselineError::Conflict);
        }
        Ok((previous, image_id))
    }

    fn recover(
        &self,
        change: &Change<'_>,
        journal: &Journal,
        installed: &Installed,
        lock: &File,
    ) -> Result<Outcome, BaselineError> {
        let (previous, previous_id) = self.previous_image(change, journal)?;
        let mut committed = change.committed(&self.base, journal)?;
        if committed.override_revision == 1 && installed.override_revision == 0 {
            committed.override_revision = 0;
        }
        if !installed.matches_revision(&journal.before) && !installed.matches_revision(&committed) {
            return Err(BaselineError::Conflict);
        }
        let base_hashes = self.project.model_hashes()?;
        let mut recovered = journal.before.clone();
        if let Some(entry) = self.inspect_selected(change, journal)? {
            let container = entry.container;
            if self.project.matches_model(&container, &base_hashes)
                && container.reference == previous
                && container.image_id == previous_id
            {
                if container.matches_state(&crate::release::FixtureState::Healthy) {
                    recovered
                        .containers
                        .insert(change.service.to_owned(), entry.id);
                    return self.finish(&recovered, Outcome::Recovered);
                }
            } else {
                let snapshot = self.project.root.join(change.file_name());
                if read_private(&snapshot)?.as_deref() != Some(&change.snapshot) {
                    return Err(BaselineError::Conflict);
                }
                let target = Project {
                    snapshot: &snapshot,
                    ..self.project
                };
                if !target.matches_model(&container, &target.model_hashes()?)
                    || container.reference != change.reference
                    || container.image_id != inspect_fixture_image(change.reference, true)?
                {
                    return Err(BaselineError::Conflict);
                }
            }
        }
        if !recreate(&self.project, change.service, lock)? {
            return Err(BaselineError::RecoveryRequired);
        }
        let id = self.wait_selected(
            change,
            journal,
            &self.project,
            &base_hashes,
            previous,
            &previous_id,
        )?;
        recovered.containers.insert(change.service.to_owned(), id);
        self.finish(&recovered, Outcome::Recovered)
    }

    fn wait_selected(
        &self,
        change: &Change<'_>,
        journal: &Journal,
        model: &Project<'_>,
        hashes: &Identities,
        reference: &str,
        image_id: &str,
    ) -> Result<String, BaselineError> {
        let started = Instant::now();
        loop {
            if let Some(entry) = self.inspect_selected(change, journal)? {
                let container = entry.container;
                if !model.matches_model(&container, hashes)
                    || container.reference != reference
                    || container.image_id != image_id
                {
                    return Err(BaselineError::RuntimeMismatch);
                }
                if container.matches_state(&crate::release::FixtureState::Healthy) {
                    return Ok(entry.id);
                }
                if container.status == "exited" || container.health.as_deref() == Some("unhealthy")
                {
                    return Err(BaselineError::RuntimeMismatch);
                }
            }
            if started.elapsed() >= READY_TIMEOUT {
                return Err(BaselineError::RuntimeMismatch);
            }
            sleep(Duration::from_millis(250));
        }
    }

    fn finish(&self, installed: &Installed, outcome: Outcome) -> Result<Outcome, BaselineError> {
        persist_state(self.project.root, BASELINE, installed)
            .map_err(|_| BaselineError::RecoveryRequired)?;
        self.clear_journal()?;
        Ok(outcome)
    }

    fn clear_journal(&self) -> Result<(), BaselineError> {
        let root = self.project.root;
        fs::remove_file(root.join(JOURNAL))
            .and_then(|()| File::open(root)?.sync_all())
            .map_err(|_| BaselineError::RecoveryRequired)
    }
}

impl Installed {
    fn matches_revision(&self, other: &Self) -> bool {
        self.baseline == other.baseline
            && self.override_approval == other.override_approval
            && self.override_revision == other.override_revision
            && self.previous_override == other.previous_override
    }
}

impl<'a> Change<'a> {
    fn from_plan(
        plan: &'a ComponentPlan,
        fixture: &FixtureBaseline,
        candidate: &'a VerifiedManifest,
    ) -> Result<Option<Self>, ReleaseError> {
        let Some((service, role, reference)) = plan.fixture_change(fixture)? else {
            return Ok(None);
        };
        let snapshot = fixture.override_snapshot(service, reference)?;
        Ok(Some(Self {
            service,
            role,
            reference,
            candidate_manifest_sha256: candidate.manifest_sha256(),
            snapshot_sha256: sha256(&snapshot),
            snapshot,
        }))
    }

    fn file_name(&self) -> String {
        format!("alpha.override-{}.json", self.snapshot_sha256)
    }

    fn effective(&self, base: &Intent) -> Intent {
        let mut effective = base.clone();
        effective.compose_sha256.clone_from(&self.snapshot_sha256);
        effective
            .images
            .insert(self.role.to_owned(), self.reference.to_owned());
        effective
            .overrides
            .insert(self.role.to_owned(), self.reference.to_owned());
        effective
    }

    fn committed(&self, base: &Intent, journal: &Journal) -> Result<Installed, BaselineError> {
        let mut installed = journal.before.clone();
        installed.baseline = self.effective(base);
        if let Some(approval) = installed.override_approval.take() {
            let reference = journal
                .before
                .baseline
                .overrides
                .get(self.role)
                .ok_or(BaselineError::Conflict)?;
            installed.previous_override = Some(PreviousOverride {
                reference: reference.clone(),
                approval,
            });
        }
        installed.override_revision = if installed.previous_override.is_some() {
            2
        } else {
            1
        };
        installed.override_approval = Some(OverrideApproval {
            candidate_manifest_sha256: self.candidate_manifest_sha256.to_owned(),
            plan_sha256: journal.plan_sha256.clone(),
        });
        Ok(installed)
    }
}

fn recreate(project: &Project<'_>, service: &str, lock: &File) -> Result<bool, BaselineError> {
    let mut command = project.compose();
    command.args([
        "up",
        "--detach",
        "--no-deps",
        "--no-build",
        "--pull",
        "never",
        "--force-recreate",
        service,
    ]);
    // Keep the exclusive lock alive in the foreground Docker/Compose command if erpctl is killed.
    let stdin = lock
        .try_clone()
        .map_err(|_| BaselineError::RecoveryRequired)?;
    run_command_with_io(
        command,
        Duration::from_secs(60),
        stdin.into(),
        Stdio::null(),
    )
    .ok()
    .flatten()
    .ok_or(BaselineError::RecoveryRequired)
}

fn image_cached(reference: &str) -> Result<bool, BaselineError> {
    let table = docker(&[
        "image",
        "ls",
        // Digest-only pulls have no tag and can be hidden without --all.
        "--all",
        "--digests",
        "--no-trunc",
        "--format",
        "{{.Repository}}@{{.Digest}}",
    ])?;
    Ok(table.lines().any(|entry| entry == reference))
}

fn read_state<T: serde::de::DeserializeOwned>(
    root: &Path,
    name: &str,
) -> Result<Option<T>, BaselineError> {
    read_private(&root.join(name))?
        .map(|bytes| serde_json::from_slice(&bytes).map_err(|_| BaselineError::Conflict))
        .transpose()
}

fn sha256(bytes: &[u8]) -> String {
    hex::encode(Sha256::digest(bytes))
}
