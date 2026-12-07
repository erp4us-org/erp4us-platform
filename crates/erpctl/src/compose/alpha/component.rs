//! Approve and apply a single fixture override against the observed deployment.

use std::{
    fs::{self, File},
    path::Path,
    process::Stdio,
    thread::sleep,
    time::{Duration, Instant},
};

use super::{
    BASELINE, BaselineError, INTENT, Identities, Inputs, Installed, Intent, LOCAL_HOST,
    OverrideApproval, Project, SNAPSHOT, daemon_id, decode, docker, encode, full_id,
    inspect_fixture_image, local_docker, lock_operations, put_fixed, read_private,
    run_command_with_io, valid_project,
};
use crate::{
    compose::{InstallError, update::persist_state},
    config::{DeploymentConfig, Profile},
    release::{
        Channel, ComponentPlan, ComponentSelection, FixtureBaseline, ReleaseError, VerifiedManifest,
    },
};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

const JOURNAL: &str = "alpha.component.incomplete.json";
const READY_TIMEOUT: Duration = Duration::from_secs(12);

pub struct ComponentInputs<'a> {
    pub base: Inputs<'a>,
    pub candidate: &'a VerifiedManifest,
    pub candidate_bundle: &'a Path,
    pub selection: ComponentSelection<'a>,
}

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

struct Runtime<'a> {
    project: Project<'a>,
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
    let base = inputs.base;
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
    let fixture =
        base.manifest
            .fixture_baseline(base.bundle, base.client_version, base.operator_config)?;
    let plan = base.manifest.plan_component(
        base.bundle,
        inputs.candidate,
        inputs.candidate_bundle,
        &inputs.selection,
        base.client_version,
    )?;
    let change = plan
        .fixture_change(&fixture)?
        .map(|(service, role, reference)| {
            let snapshot = fixture.override_snapshot(service, reference)?;
            Ok::<_, ReleaseError>(Change {
                service,
                role,
                reference,
                candidate_manifest_sha256: inputs.candidate.manifest_sha256(),
                snapshot_sha256: sha256(&snapshot),
                snapshot,
            })
        })
        .transpose()?;
    let snapshot = root.join(SNAPSHOT);
    let runtime = Runtime {
        project: Project {
            root: &root,
            name: base.project,
            snapshot: &snapshot,
        },
        base: Intent::new(&config, &base, &fixture)?,
        fixture,
        compose_version: docker(&["compose", "version", "--short"])?,
    };
    if read_private(&root.join(INTENT))?.as_deref() != Some(&encode(&runtime.base)?)
        || read_private(&snapshot)?.as_deref() != Some(&runtime.fixture.snapshot)
    {
        return Err(BaselineError::Conflict);
    }
    let installed: Installed = read_state(&root, BASELINE)?.ok_or(BaselineError::Conflict)?;

    if let Action::Recover(expected) = action {
        let journal: Journal = read_state(&root, JOURNAL)?.ok_or(BaselineError::NoRecovery)?;
        let change = change.as_ref().ok_or(ReleaseError::StaleComponentPlan)?;
        if journal.before.baseline != runtime.base
            || journal.before.override_approval.is_some()
            || journal.plan_sha256 != expected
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

    if !installed.baseline.overrides.is_empty() {
        return Err(ReleaseError::IncompatibleComponent(
            "sequential fixture overrides are unsupported",
        )
        .into());
    }
    if installed.baseline != runtime.base || installed.override_approval.is_some() {
        return Err(BaselineError::Conflict);
    }
    let resources = runtime.resources()?;
    runtime.verify_base(&installed, &resources)?;
    let plan_sha256 = runtime.approval(&plan, change.as_ref(), &installed, &resources)?;
    match action {
        Action::Plan => {
            let pull_required = match &change {
                Some(change) => !image_cached(change.reference)?,
                None => false,
            };
            let effective_compose_sha256 = match change {
                Some(change) => change.snapshot_sha256,
                None => runtime.base.compose_sha256,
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

    fn verify_base(
        &self,
        installed: &Installed,
        resources: &Resources,
    ) -> Result<(), BaselineError> {
        let (containers, image_ids) = self.project.observe(&self.fixture)?;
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
        let hashes = self.project.model_hashes()?;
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
                || !self.project.matches_model(&container, &hashes)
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
                self.verify_base(&journal.before, &journal.resources)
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
        self.verify_base(&journal.before, &journal.resources)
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
            let mut effective = journal.before.clone();
            effective.baseline = change.effective(&self.base);
            effective.override_approval = Some(change.approval(&journal));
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

    fn previous_image(
        &self,
        change: &Change<'_>,
        journal: &Journal,
    ) -> Result<(&str, String), BaselineError> {
        let previous = self
            .base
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
        let is_base = installed.baseline == self.base && installed.override_approval.is_none();
        let is_target = installed.baseline == change.effective(&self.base)
            && installed.override_approval.as_ref() == Some(&change.approval(journal));
        if !is_base && !is_target {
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

impl Change<'_> {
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

    fn approval(&self, journal: &Journal) -> OverrideApproval {
        OverrideApproval {
            candidate_manifest_sha256: self.candidate_manifest_sha256.to_owned(),
            plan_sha256: journal.plan_sha256.clone(),
        }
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
