use std::{
    ffi::OsString,
    fs::File,
    io::{self, Write},
    net::IpAddr,
    path::PathBuf,
    process::ExitCode,
};

use clap::{Args, Parser, Subcommand, ValueEnum};
use erpctl::compose::alpha::{self, BaselineError, component};
use erpctl::compose::backup::{self, BackupError};
use erpctl::compose::reset::{self, ResetError};
use erpctl::compose::update::{self, DownloadError};
use erpctl::compose::{self, Control, InstallError, ProbeError};
use erpctl::config::{ConfigError, DeploymentConfig, Profile};
use erpctl::release::{
    Architecture, Channel, ComponentSelection, Manifest, ReleaseError, SignatureCheck, TrustPolicy,
    VerifiedManifest,
};
use erpctl::stack::{self, InitOptions, StackError, StackProfile, UpOptions};
use semver::Version;
use serde::Serialize;

const VERSION: &str = env!("CARGO_PKG_VERSION");

#[derive(Parser)]
#[command(version, about = "Operate erp4us deployments")]
struct Cli {
    #[arg(long, global = true, value_enum, default_value_t = Output::Text)]
    output: Output,

    /// Operator-owned private deployment directory (its parent must exist).
    #[arg(long, global = true, default_value = ".erp4us")]
    root: PathBuf,

    /// erp4us-platform directory with compose.yaml and images.lock (for up, down, compose).
    #[arg(long, global = true, default_value = ".")]
    platform_dir: PathBuf,

    #[command(subcommand)]
    command: Command,
}

#[derive(Clone, Copy, PartialEq, Eq, ValueEnum)]
enum Output {
    Text,
    Json,
}

#[derive(Subcommand)]
enum Command {
    /// Initialize the deployment and generate every secret and certificate of the stack.
    Init {
        #[arg(long, value_enum, default_value_t = Profile::Production)]
        profile: Profile,
        #[arg(long, value_enum)]
        channel: Option<Channel>,
        #[arg(long)]
        dry_run: bool,
        /// Host name users open over HTTPS [default: erp4us.localhost].
        #[arg(long)]
        host: Option<String>,
        /// HTTPS port of the host [default: 443].
        #[arg(long, value_parser = clap::value_parser!(u16).range(1..))]
        port: Option<u16>,
        /// Address the HTTPS port binds to [default: 127.0.0.1].
        #[arg(long)]
        listen: Option<IpAddr>,
    },
    /// Start the stack (core plus selected profiles) and wait until it is healthy.
    Up {
        /// Business profiles to add to the core; repeat or use `all`.
        #[arg(long = "profile", value_enum)]
        profiles: Vec<StackProfile>,
        /// Development only: build the Backend images from this erp4us checkout.
        #[arg(long)]
        build_from: Option<PathBuf>,
        /// Development only: build the Workspace UI image from this erp4us-ui checkout.
        #[arg(long)]
        ui_from: Option<PathBuf>,
        /// Seconds to wait for health after starting the containers.
        #[arg(long, default_value_t = 600)]
        wait_timeout: u64,
    },
    /// Stop and remove the stack's containers; data stays unless --volumes.
    Down {
        /// Also delete every database, document and key store. Cannot be undone.
        #[arg(long)]
        volumes: bool,
    },
    /// Run a docker compose subcommand on the stack, e.g. `erpctl compose -- logs keycloak`.
    Compose {
        #[arg(trailing_var_arg = true, allow_hyphen_values = true, required = true)]
        args: Vec<OsString>,
    },
    /// Install the loopback-only Master Data development stack from a signed release.
    Install {
        #[command(flatten)]
        release: ReleaseInput,
        #[arg(long, default_value_t = 8080, value_parser = clap::value_parser!(u16).range(1..))]
        port: u16,
        #[arg(long)]
        dry_run: bool,
    },
    /// Inspect local deployment configuration, never secrets.
    Config {
        #[command(subcommand)]
        command: ConfigCommand,
    },
    /// Check local configuration, Compose and Docker access without changing services.
    Doctor,
    /// Show local install state and the last observed loopback readiness.
    Status {
        /// Exit unsuccessfully unless the installed deployment is ready.
        #[arg(long)]
        require_ready: bool,
    },
    /// Report recorded and verified candidate versions for this development project.
    RuntimeVersions {
        #[arg(long)]
        project: String,
        #[command(subcommand)]
        candidate: Option<RuntimeVersionCandidate>,
    },
    /// Start an existing development installation without pulling or creating containers.
    Start,
    /// Stop the development stack without deleting persistent data.
    Stop,
    /// Stop and start the existing development stack without deleting data.
    Restart,
    /// Serve or reconcile the local Diagnostics manufacturing restart adapter.
    #[cfg(target_os = "linux")]
    RestartAgent {
        #[command(subcommand)]
        command: RestartAgentCommand,
    },
    /// Print the erpctl version.
    Version,
    /// Prepare or verify the installed baseline of an isolated nightly fixture.
    Alpha {
        #[command(subcommand)]
        command: AlphaCommand,
    },
    /// Inspect local release metadata without deploying it.
    Release {
        #[command(subcommand)]
        command: ReleaseCommand,
    },
    /// Prepare changes to a registered deployment using verified release metadata.
    Update {
        #[command(subcommand)]
        command: UpdateCommand,
    },
    /// Create, inspect, verify or restore a scoped development backup.
    Backup {
        #[command(subcommand)]
        command: BackupCommand,
    },
    /// Inspect a synthetic demo reset scope without executing it.
    Reset {
        #[command(subcommand)]
        command: ResetCommand,
    },
}

#[derive(Subcommand)]
enum ResetCommand {
    /// Report a read-only plan from the current registered demo state.
    Plan(ResetInput),
    /// Recompute a reviewed plan and refuse changed or unverified state.
    Preflight {
        #[command(flatten)]
        input: ResetInput,
        #[arg(long)]
        expected_plan_sha256: String,
    },
}

#[derive(Subcommand)]
enum RuntimeVersionCandidate {
    /// Verify a local candidate against the pinned release policy; never pull it.
    Candidate(ReleaseInput),
}

#[derive(Args)]
struct ResetInput {
    #[arg(long)]
    deployment_id: uuid::Uuid,
    #[command(flatten)]
    effective: ReleaseInput,
    /// Optional signed update; the default reset keeps the effective image.
    #[arg(long, requires = "update_signature")]
    update_manifest: Option<PathBuf>,
    #[arg(long, requires = "update_manifest")]
    update_signature: Option<PathBuf>,
}

#[cfg(target_os = "linux")]
#[derive(Subcommand)]
enum RestartAgentCommand {
    /// Listen on a new Unix socket in an operator-owned runtime directory.
    Serve {
        #[arg(long)]
        socket: PathBuf,
    },
    /// Verify the original container is healthy and release the recovery block.
    Recover {
        #[arg(long)]
        operation_id: uuid::Uuid,
    },
}

#[derive(Subcommand)]
enum AlphaCommand {
    /// Bind an authenticated fixture snapshot to an unused local Compose project.
    Prepare(AlphaInput),
    /// Record the baseline after verifying the prepared project on the local daemon.
    Attest(AlphaInput),
    /// Report a selective plan bound to the attested local fixture.
    PlanComponent(AlphaComponentInput),
    /// Apply only the exact runtime-bound plan approved by its SHA-256.
    ApplyComponent {
        #[command(flatten)]
        input: AlphaComponentInput,
        #[arg(long)]
        expected_plan_sha256: String,
    },
    /// Restore the previous digest for an interrupted approved plan.
    RecoverComponent {
        #[command(flatten)]
        input: AlphaComponentInput,
        #[arg(long)]
        expected_plan_sha256: String,
    },
}

#[derive(Args)]
struct AlphaComponentInput {
    #[command(flatten)]
    component: ComponentInput,
    #[arg(long)]
    project: String,
    #[arg(long)]
    operator_config: Option<PathBuf>,
    /// Signed bundles for committed overrides, oldest first (one triple per override).
    #[arg(long, num_args = 3, value_names = ["MANIFEST", "SIGNATURE", "BUNDLE"])]
    prior_override: Vec<PathBuf>,
}

#[derive(Args)]
struct ComponentInput {
    #[arg(long)]
    base_manifest: PathBuf,
    #[arg(long)]
    base_signature: PathBuf,
    #[arg(long)]
    base_bundle: PathBuf,
    /// Independently recorded SHA-256 of the current curated alpha baseline.
    #[arg(long)]
    expected_base_sha256: String,
    #[command(flatten)]
    candidate: ReleaseInput,
    #[arg(long)]
    bundle: PathBuf,
    #[arg(long)]
    image_role: String,
    /// Exact OCI manifest digest (sha256:...).
    #[arg(long)]
    digest: String,
}

impl ComponentInput {
    fn verify(
        &self,
        policy: &TrustPolicy,
    ) -> Result<(VerifiedManifest, VerifiedManifest), CliError> {
        Ok((
            read_verified(
                &self.base_manifest,
                &self.base_signature,
                policy,
                Channel::Nightly,
            )?,
            read_verified(
                &self.candidate.manifest,
                &self.candidate.signature,
                policy,
                Channel::Nightly,
            )?,
        ))
    }

    fn selection(&self) -> ComponentSelection<'_> {
        ComponentSelection {
            expected_base_sha256: &self.expected_base_sha256,
            image_role: &self.image_role,
            digest: &self.digest,
        }
    }
}

#[derive(Args)]
struct AlphaInput {
    #[command(flatten)]
    release: ReleaseInput,
    #[arg(long)]
    bundle: PathBuf,
    #[arg(long)]
    project: String,
    #[arg(long)]
    operator_config: Option<PathBuf>,
}

#[derive(Subcommand)]
enum BackupCommand {
    /// Quiesce Master Data, create a verified archive, and resume the service.
    Create,
    /// List complete backup bundles in the local deployment.
    List,
    /// Check a local bundle's archive size and SHA-256 without accessing Docker.
    Verify { bundle: PathBuf },
    /// Restore a verified backup into a separate empty development deployment.
    Restore {
        bundle: PathBuf,
        /// Explicitly allow restoring into the selected empty target.
        #[arg(long)]
        yes: bool,
    },
}

#[derive(Subcommand)]
enum UpdateCommand {
    /// Build a read-only plan from the explicitly reported installed version.
    Plan {
        #[arg(long)]
        from: Version,
        #[command(flatten)]
        release: ReleaseInput,
    },
    /// Plan one reviewed development image override without changing a deployment.
    PlanComponent {
        #[command(flatten)]
        input: ComponentInput,
        /// Reject if the regenerated plan differs from this previously reported SHA-256.
        #[arg(long)]
        expected_plan_sha256: Option<String>,
    },
    /// Pull signed update images without changing the installed development stack.
    Download {
        #[command(flatten)]
        release: ReleaseInput,
        /// Validate inputs and show the planned pulls without contacting Docker.
        #[arg(long)]
        dry_run: bool,
    },
    /// Inspect local update metadata without accessing Docker.
    Status {
        /// Report which release is recorded if an apply or recovery may be incomplete.
        #[arg(long)]
        recovery: bool,
    },
    /// Apply a signed development update that requires no migration.
    Install {
        #[arg(long)]
        source_manifest: PathBuf,
        #[arg(long)]
        source_signature: PathBuf,
        #[command(flatten)]
        release: ReleaseInput,
        /// Explicitly allow stopping and replacing Master Data.
        #[arg(long)]
        yes: bool,
        /// Validate the signed upgrade without touching Docker.
        #[arg(long)]
        dry_run: bool,
    },
    /// Reconcile an interrupted development update to the last committed release.
    Recover {
        /// Explicitly allow stopping and reconciling Master Data.
        #[arg(long)]
        yes: bool,
    },
}

#[derive(Subcommand)]
enum ConfigCommand {
    /// Validate the local deployment configuration.
    Validate,
    /// Show the deployment identity, profile and channel.
    Show,
}

#[derive(Subcommand)]
enum ReleaseCommand {
    /// Verify a release against a pinned policy without accessing Docker.
    Verify {
        #[command(flatten)]
        release: ReleaseInput,
        #[arg(long, value_enum)]
        channel: Channel,
    },
    /// Authenticate a nightly alpha bundle and optionally write its validated Compose model.
    VerifyBundle {
        #[command(flatten)]
        release: ReleaseInput,
        /// Select the isolated, synthetic restricted development-alpha inventory.
        #[arg(long)]
        restricted_development_alpha: bool,
        /// Select the separately reviewed isolated HTTPS domain rehearsal inventory.
        #[arg(long, conflicts_with = "restricted_development_alpha")]
        domain_alpha_rehearsal: bool,
        /// Select the separately reviewed access-controlled domain installation inventory.
        #[arg(long, conflicts_with_all = ["restricted_development_alpha", "domain_alpha_rehearsal"])]
        domain_alpha_private: bool,
        /// Select the reviewed restricted Alpha.3 private clean-install candidate.
        #[arg(long, conflicts_with_all = ["restricted_development_alpha", "domain_alpha_rehearsal", "domain_alpha_private"])]
        alpha3_restricted_private: bool,
        #[arg(long)]
        bundle: PathBuf,
        /// Write the validated snapshot to a new file in an operator-controlled directory.
        #[arg(long)]
        compose_output: Option<PathBuf>,
        /// Read local hex secret slots from a private operator-owned JSON file.
        #[arg(long, requires = "compose_output")]
        operator_config: Option<PathBuf>,
    },
    /// Validate a local manifest and optionally check a trusted pin or signature.
    Validate {
        manifest: PathBuf,
        #[arg(long)]
        sha256: Option<String>,
        /// Detached 64-byte Ed25519 signature.
        #[arg(long, requires = "public_key")]
        signature: Option<PathBuf>,
        /// Independently trusted public key (64 lowercase hexadecimal characters).
        #[arg(long, requires = "signature")]
        public_key: Option<String>,
        #[arg(long, value_enum)]
        channel: Option<Channel>,
        #[arg(long)]
        from: Option<Version>,
    },
}

#[derive(Args)]
struct ReleaseInput {
    #[arg(long)]
    manifest: PathBuf,
    /// Signed release statement (JSON).
    #[arg(long)]
    signature: PathBuf,
    /// Release trust policy (JSON).
    #[arg(long)]
    trust_policy: PathBuf,
    /// Independently provisioned SHA-256 pin for the current trust policy.
    #[arg(long)]
    trust_sha256: String,
}

impl ReleaseInput {
    fn policy(&self) -> Result<TrustPolicy, CliError> {
        let file = File::open(&self.trust_policy)
            .map_err(|error| ReleaseError::ReadPolicy(error.kind()))?;
        Ok(TrustPolicy::read(file, &self.trust_sha256)?)
    }

    fn verify(self, channel: Channel) -> Result<VerifiedManifest, CliError> {
        let policy = self.policy()?;
        read_verified(self.manifest, self.signature, &policy, channel)
    }
}

#[derive(Debug, thiserror::Error)]
enum CliError {
    #[error("cannot open the manifest ({0})")]
    Open(io::ErrorKind),
    #[error("cannot open the detached signature ({0})")]
    OpenSignature(io::ErrorKind),
    #[error("the installed erpctl build has an invalid version")]
    Version,
    #[error("the installed deployment did not respond as ready")]
    DeploymentNotReady,
    #[error("the deployment requires operator recovery")]
    DeploymentRecoveryRequired,
    #[error(transparent)]
    Release(#[from] ReleaseError),
    #[error(transparent)]
    Config(#[from] ConfigError),
    #[error(transparent)]
    Probe(#[from] ProbeError),
    #[error(transparent)]
    Install(#[from] InstallError),
    #[error(transparent)]
    Backup(BackupError),
    #[error(transparent)]
    Download(DownloadError),
    #[error(transparent)]
    Baseline(BaselineError),
    #[error(transparent)]
    Reset(ResetError),
    #[error(transparent)]
    Stack(#[from] StackError),
    #[error("docker compose exited with status {0}")]
    Passthrough(i32),
    #[error("cannot write command output")]
    Output,
}

impl From<ResetError> for CliError {
    fn from(error: ResetError) -> Self {
        match error {
            ResetError::Install(error) => Self::Install(error),
            ResetError::Release(error) => Self::Release(error),
            error => Self::Reset(error),
        }
    }
}

impl From<BaselineError> for CliError {
    fn from(error: BaselineError) -> Self {
        match error {
            BaselineError::Install(error) => Self::Install(error),
            BaselineError::Release(error) => Self::Release(error),
            error => Self::Baseline(error),
        }
    }
}

impl From<BackupError> for CliError {
    fn from(error: BackupError) -> Self {
        match error {
            BackupError::Install(error) => Self::Install(error),
            error => Self::Backup(error),
        }
    }
}

impl From<DownloadError> for CliError {
    fn from(error: DownloadError) -> Self {
        match error {
            DownloadError::Install(error) => Self::Install(error),
            DownloadError::Release(error) => Self::Release(error),
            error => Self::Download(error),
        }
    }
}

impl CliError {
    fn kind(&self) -> (&'static str, u8) {
        match self {
            Self::Open(_) | Self::Release(ReleaseError::Read(_)) => ("manifest_io", 3),
            Self::Release(ReleaseError::DigestMismatch) => ("digest_mismatch", 4),
            Self::Release(ReleaseError::BundleDigest(_)) => ("bundle_digest_mismatch", 4),
            Self::Release(ReleaseError::BundleRead(_)) => ("bundle_io", 3),
            Self::Release(ReleaseError::InvalidBundle(_) | ReleaseError::BundleRequired) => {
                ("invalid_bundle", 6)
            }
            Self::Release(ReleaseError::SignatureMismatch) => ("signature_mismatch", 4),
            Self::Release(ReleaseError::ReadPolicy(_)) => ("trust_policy_io", 3),
            Self::Release(ReleaseError::PolicyMismatch) => ("trust_policy_mismatch", 4),
            Self::Release(ReleaseError::InactivePolicy | ReleaseError::UnauthorizedSigner) => {
                ("release_trust_denied", 4)
            }
            Self::Release(ReleaseError::InvalidTrust) => ("invalid_release_trust", 6),
            Self::Release(ReleaseError::StaleComponentPlan) => ("stale_component_plan", 8),
            Self::Release(ReleaseError::IncompatibleComponent(_)) => ("incompatible_component", 5),
            Self::OpenSignature(_) | Self::Release(ReleaseError::ReadSignature(_)) => {
                ("signature_io", 3)
            }
            Self::Release(ReleaseError::InvalidPublicKey | ReleaseError::InvalidSignature) => {
                ("invalid_signature_input", 6)
            }
            Self::Release(
                ReleaseError::ChannelMismatch
                | ReleaseError::ClientTooOld
                | ReleaseError::UnsupportedUpgrade
                | ReleaseError::UnsupportedArchitecture
                | ReleaseError::UnsupportedImageSet,
            ) => ("incompatible_release", 5),
            Self::Release(_) => ("invalid_manifest", 6),
            Self::Config(ConfigError::NotInitialized) => ("not_initialized", 7),
            Self::Config(ConfigError::Conflict) => ("deployment_conflict", 8),
            Self::Config(ConfigError::Io(_)) => ("config_io", 3),
            Self::Config(ConfigError::Serialize) => ("internal", 1),
            Self::Config(_) => ("invalid_config", 6),
            Self::Probe(ProbeError::DockerMissing) => ("docker_missing", 9),
            Self::Probe(ProbeError::ComposeUnavailable) => ("compose_unavailable", 9),
            Self::Probe(ProbeError::DaemonUnavailable) => ("docker_daemon_unavailable", 9),
            Self::Probe(ProbeError::Timeout) => ("docker_timeout", 9),
            Self::Probe(ProbeError::Io(_)) => ("docker_io", 9),
            Self::DeploymentNotReady => ("deployment_not_ready", 9),
            Self::DeploymentRecoveryRequired => ("recovery_required", 8),
            Self::Install(InstallError::Locked) => ("operation_locked", 8),
            Self::Install(InstallError::ReleaseConflict) => ("install_conflict", 8),
            Self::Install(InstallError::AlphaState) => ("alpha_lifecycle_unsupported", 5),
            Self::Install(InstallError::NotInstalled) => ("not_installed", 7),
            Self::Install(InstallError::RestoreIncomplete | InstallError::UpdateIncomplete) => {
                ("recovery_required", 8)
            }
            Self::Install(InstallError::Io(_)) => ("install_io", 3),
            Self::Install(InstallError::UnsafeInput | InstallError::UnsupportedProfile) => {
                ("invalid_install_target", 6)
            }
            Self::Install(_) => ("install_failed", 9),
            Self::Backup(BackupError::Confirmation) => ("confirmation_required", 6),
            Self::Backup(BackupError::Integrity) => ("backup_integrity", 4),
            Self::Backup(BackupError::Io(_)) => ("backup_io", 3),
            Self::Backup(BackupError::IncompatibleTarget | BackupError::TargetInspection(_)) => {
                ("invalid_restore_target", 8)
            }
            Self::Backup(BackupError::RestoreFailed(_)) => ("recovery_required", 8),
            Self::Backup(BackupError::NotReady | BackupError::Resume) => ("backup_failed", 9),
            Self::Backup(_) => ("invalid_backup", 6),
            Self::Download(DownloadError::VersionConflict) => ("release_version_conflict", 8),
            Self::Download(DownloadError::Confirmation) => ("confirmation_required", 6),
            Self::Download(DownloadError::WrongSource | DownloadError::IncompatibleChange) => {
                ("incompatible_release", 5)
            }
            Self::Download(DownloadError::NoRecovery) => ("no_update_recovery", 7),
            Self::Download(DownloadError::ApplyInterrupted(_)) => ("recovery_required", 8),
            Self::Download(DownloadError::NotReady | DownloadError::RecoveryImageUnavailable) => {
                ("update_preflight_failed", 9)
            }
            Self::Download(_) => ("update_download_failed", 9),
            Self::Baseline(BaselineError::InvalidTarget) => ("invalid_alpha_target", 6),
            Self::Baseline(BaselineError::Conflict) => ("alpha_baseline_conflict", 8),
            Self::Baseline(BaselineError::RecoveryRequired) => ("recovery_required", 8),
            Self::Baseline(BaselineError::NoRecovery) => ("no_update_recovery", 7),
            Self::Baseline(BaselineError::RolledBack) => ("alpha_component_rolled_back", 9),
            Self::Baseline(_) => ("alpha_runtime_mismatch", 9),
            Self::Reset(ResetError::Target) => ("invalid_reset_target", 6),
            Self::Reset(ResetError::Registration) => ("invalid_reset_registration", 6),
            Self::Reset(ResetError::ReleaseState) => ("invalid_reset_release", 5),
            Self::Reset(ResetError::Evidence) => ("reset_evidence_mismatch", 9),
            Self::Reset(ResetError::Stale) => ("stale_reset_plan", 8),
            Self::Reset(ResetError::Install(_) | ResetError::Release(_)) => ("internal", 1),
            Self::Stack(
                StackError::InvalidHost
                | StackError::UnsupportedPath
                | StackError::InvalidLock(_)
                | StackError::InvalidCheckout(..)
                | StackError::MissingPlatformFile(_),
            ) => ("invalid_stack_input", 6),
            Self::Stack(StackError::NotInitialized) => ("not_initialized", 7),
            Self::Stack(StackError::Conflict(_) | StackError::LegacyInstall) => {
                ("deployment_conflict", 8)
            }
            Self::Stack(StackError::UnsafeState) => ("invalid_config", 6),
            Self::Stack(StackError::Unpublished(_)) => ("images_unpublished", 5),
            Self::Stack(StackError::Io(_)) => ("stack_io", 3),
            Self::Stack(StackError::DockerMissing) => ("docker_missing", 9),
            Self::Stack(StackError::Compose(_) | StackError::Timeout(_)) => ("compose_failed", 9),
            Self::Stack(_) => ("internal", 1),
            Self::Passthrough(_) => ("compose_failed", 9),
            Self::Version | Self::Output => ("internal", 1),
        }
    }
}

fn main() -> ExitCode {
    let cli = Cli::parse();
    match run(cli.command, cli.output, &cli.root, &cli.platform_dir) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            let (code, status) = error.kind();
            let message = error.to_string();
            if cli.output == Output::Json {
                eprintln!("{}", serde_json::json!({"code": code, "message": message}));
            } else {
                eprintln!("erpctl: {message}");
            }
            ExitCode::from(status)
        }
    }
}

fn run(
    command: Command,
    output: Output,
    root: &std::path::Path,
    platform: &std::path::Path,
) -> Result<(), CliError> {
    match command {
        Command::Up {
            profiles,
            build_from,
            ui_from,
            wait_timeout,
        } => {
            let result = stack::up(
                root,
                platform,
                &UpOptions {
                    profiles,
                    backend: build_from,
                    ui: ui_from,
                    wait_timeout,
                },
            )?;
            write_result(
                output,
                &result,
                format_args!(
                    "erp4us is running at {}\nSign in as {}; the first-login password is in {} \
                     (Keycloak asks you to replace it).\nTo avoid browser warnings, trust {}.",
                    result.url,
                    result.admin_user,
                    result.admin_password_file.display(),
                    result.ca_certificate.display(),
                ),
            )
        }
        Command::Down { volumes } => {
            stack::down(root, platform, volumes)?;
            write_result(
                output,
                &serde_json::json!({"state": "down", "volumes_deleted": volumes}),
                format_args!(
                    "Stack stopped{}",
                    if volumes {
                        " and its data deleted"
                    } else {
                        "; data kept"
                    }
                ),
            )
        }
        Command::Compose { args } => {
            let status = stack::passthrough(root, platform, &args)?;
            match status.code() {
                Some(0) => Ok(()),
                code => Err(CliError::Passthrough(code.unwrap_or(-1))),
            }
        }
        Command::Reset { command } => {
            let (input, expected) = match command {
                ResetCommand::Plan(input) => (input, None),
                ResetCommand::Preflight {
                    input,
                    expected_plan_sha256,
                } => (input, Some(expected_plan_sha256)),
            };
            let policy = input.effective.policy()?;
            let effective = read_verified(
                input.effective.manifest,
                input.effective.signature,
                &policy,
                Channel::Nightly,
            )?;
            let update = input
                .update_manifest
                .zip(input.update_signature)
                .map(|(manifest, signature)| {
                    read_verified(manifest, signature, &policy, Channel::Nightly)
                })
                .transpose()?;
            let result = reset::plan(
                root,
                input.deployment_id,
                &effective,
                update.as_ref(),
                &client_version()?,
                expected.as_deref(),
            )?;
            let text = serde_json::to_string_pretty(&result).map_err(|_| CliError::Output)?;
            write_result(output, &result, format_args!("{text}"))
        }
        #[cfg(target_os = "linux")]
        Command::RestartAgent { command } => match command {
            RestartAgentCommand::Serve { socket } => {
                compose::restart_agent::serve(root, &socket)?;
                Ok(())
            }
            RestartAgentCommand::Recover { operation_id } => {
                compose::restart_agent::recover(root, operation_id)?;
                write_result(
                    output,
                    &serde_json::json!({"state": "reconciled"}),
                    format_args!("Manufacturing recovery reconciled"),
                )
            }
        },
        Command::Alpha { command } => {
            let (action, input) = match command {
                AlphaCommand::Prepare(input) => (alpha::Action::Prepare, input),
                AlphaCommand::Attest(input) => (alpha::Action::Attest, input),
                AlphaCommand::PlanComponent(input) => {
                    return run_alpha_component(root, output, input, component::Action::Plan);
                }
                AlphaCommand::ApplyComponent {
                    input,
                    expected_plan_sha256,
                } => {
                    return run_alpha_component(
                        root,
                        output,
                        input,
                        component::Action::Apply(&expected_plan_sha256),
                    );
                }
                AlphaCommand::RecoverComponent {
                    input,
                    expected_plan_sha256,
                } => {
                    return run_alpha_component(
                        root,
                        output,
                        input,
                        component::Action::Recover(&expected_plan_sha256),
                    );
                }
            };
            let config = DeploymentConfig::load(root)?;
            let manifest = input.release.verify(Channel::Nightly)?;
            let result = alpha::baseline(
                &config,
                root,
                alpha::Inputs {
                    project: &input.project,
                    manifest: &manifest,
                    bundle: &input.bundle,
                    operator_config: input.operator_config.as_deref(),
                    client_version: &client_version()?,
                },
                action,
            )?;
            let message = match &result {
                alpha::ResultState::Prepared { compose_file, .. } => {
                    format!("Prepared fixture snapshot: {}", compose_file.display())
                }
                alpha::ResultState::Installed(_) => {
                    "Verified installed fixture baseline".to_owned()
                }
            };
            write_result(output, &result, format_args!("{message}"))
        }
        Command::Install {
            release,
            port,
            dry_run,
        } => {
            let config = DeploymentConfig::load(root)?;
            if config.profile() != Profile::Development {
                return Err(InstallError::UnsupportedProfile.into());
            }
            let release = release.verify(config.channel())?;
            let plan = release.plan_install(
                config.channel(),
                &client_version()?,
                Architecture::current()?,
            )?;
            let result = compose::install(&config, root, &plan, port, dry_run)?;
            write_result(
                output,
                &serde_json::json!({"deployment": &result, "release": &plan}),
                format_args!(
                    "{}: {} on 127.0.0.1:{}",
                    result.action,
                    plan.platform_version(),
                    result.port
                ),
            )
        }
        Command::Init {
            profile,
            channel,
            dry_run,
            host,
            port,
            listen,
        } => {
            if host.as_deref().is_some_and(|host| !stack::valid_host(host)) {
                return Err(StackError::InvalidHost.into());
            }
            let result = DeploymentConfig::init(
                root,
                profile,
                channel.unwrap_or_else(|| profile.default_channel()),
                dry_run,
            )?;
            let summary = format!(
                "{} ({}, {})",
                result.action.description(),
                result.profile.as_str(),
                result.channel.as_str(),
            );
            if dry_run {
                return write_result(output, &result, format_args!("{summary}"));
            }
            let stack = stack::init(root, &InitOptions { host, port, listen })?;
            write_result(
                output,
                &serde_json::json!({
                    "action": result.action,
                    "profile": result.profile,
                    "channel": result.channel,
                    "deployment_id": result.deployment_id,
                    "stack": &stack,
                }),
                format_args!(
                    "{summary}\nStack secrets and certificates {} in {}\nNext: erpctl up, then open {}",
                    stack.action,
                    stack.directory.display(),
                    stack.url,
                ),
            )
        }
        Command::Config { command } => {
            let config = DeploymentConfig::load(root)?;
            match command {
                ConfigCommand::Validate => write_result(
                    output,
                    &serde_json::json!({"valid": true}),
                    format_args!("Deployment configuration is valid"),
                ),
                ConfigCommand::Show => write_result(
                    output,
                    &serde_json::json!({
                        "deployment_id": config.deployment_id(),
                        "profile": config.profile(),
                        "channel": config.channel(),
                    }),
                    format_args!(
                        "Deployment {} ({}, {})",
                        config.deployment_id(),
                        config.profile().as_str(),
                        config.channel().as_str(),
                    ),
                ),
            }
        }
        Command::Version => write_result(
            output,
            &serde_json::json!({"version": VERSION}),
            format_args!("erpctl {VERSION}"),
        ),
        Command::Doctor => {
            DeploymentConfig::load(root)?;
            compose::probe_local()?;
            write_result(
                output,
                &serde_json::json!({"config": "valid", "compose": "available", "local_docker": "reachable"}),
                format_args!("Deployment configuration, Compose and local Docker access are ready"),
            )
        }
        Command::Status { require_ready } => {
            let config = DeploymentConfig::load(root)?;
            let status = compose::status(root)?;
            if require_ready {
                match status.phase {
                    "recovery_required" => return Err(CliError::DeploymentRecoveryRequired),
                    "installed" if status.ready == Some(true) => {}
                    "installed" => return Err(CliError::DeploymentNotReady),
                    _ => return Err(InstallError::NotInstalled.into()),
                }
            }
            write_result(
                output,
                &serde_json::json!({
                    "profile": config.profile(),
                    "channel": config.channel(),
                    "install": &status,
                }),
                format_args!(
                    "{} ({}): {}",
                    config.profile().as_str(),
                    config.channel().as_str(),
                    match (status.phase, status.ready) {
                        ("recovery_required", _) =>
                            "recovery required; do not start this deployment",
                        (_, Some(true)) => "installed; loopback endpoint ready",
                        (_, Some(false)) => "installed; loopback endpoint not ready",
                        _ => status.phase,
                    },
                ),
            )
        }
        Command::RuntimeVersions { project, candidate } => {
            let config = DeploymentConfig::load(root)?;
            let installed = compose::installed_release_identity(&config, root, &project)?;
            let candidate = match candidate {
                None => serde_json::json!({"state": "not_configured"}),
                Some(RuntimeVersionCandidate::Candidate(release)) => {
                    let identity = release.verify(config.channel()).and_then(|manifest| {
                        let version = client_version()?;
                        let architecture = Architecture::current()?;
                        let plan =
                            manifest.plan_install(config.channel(), &version, architecture)?;
                        let compatible = installed.compatible_candidate(
                            &manifest,
                            &plan,
                            &version,
                            architecture,
                        );
                        Ok((plan, compatible))
                    });
                    match identity {
                        Ok((plan, compatible)) => {
                            let version = plan.platform_version();
                            let digest = plan.manifest_sha256();
                            let relation = match version.cmp_precedence(&installed.platform_version)
                            {
                                std::cmp::Ordering::Less => "older",
                                std::cmp::Ordering::Greater => "newer",
                                std::cmp::Ordering::Equal
                                    if digest == installed.manifest_sha256 =>
                                {
                                    "same"
                                }
                                std::cmp::Ordering::Equal => "version_conflict",
                            };
                            serde_json::json!({
                                "state": "verified",
                                "platform_version": version,
                                "manifest_sha256": digest,
                                "relation": relation,
                                "compatibility": if compatible { "compatible" } else { "unknown" },
                                "components": plan.components(),
                            })
                        }
                        Err(_) => serde_json::json!({"state": "unavailable"}),
                    }
                }
            };
            write_result(
                output,
                &serde_json::json!({"project": project, "installed": &installed, "candidate": candidate}),
                format_args!(
                    "Recorded release {}; candidate {}{}",
                    installed.platform_version,
                    candidate["relation"]
                        .as_str()
                        .or_else(|| candidate["state"].as_str())
                        .unwrap_or("unavailable"),
                    match candidate["compatibility"].as_str() {
                        Some("compatible") => " (compatible)",
                        Some(_) => " (compatibility unknown)",
                        None => "",
                    },
                ),
            )
        }
        Command::Start | Command::Stop | Command::Restart => {
            let config = DeploymentConfig::load(root)?;
            let action = match command {
                Command::Start => Control::Start,
                Command::Stop => Control::Stop,
                _ => Control::Restart,
            };
            let result = compose::control(&config, root, action)?;
            write_result(
                output,
                &result,
                format_args!("Deployment {}", result.action),
            )
        }
        Command::Backup { command } => match command {
            BackupCommand::Create => {
                let config = DeploymentConfig::load(root)?;
                let result = backup::create(&config, root)?;
                write_result(
                    output,
                    &result,
                    format_args!("Backup created at {}", result.bundle.display()),
                )
            }
            BackupCommand::List => {
                let config = DeploymentConfig::load(root)?;
                let entries = backup::list(&config, root)?;
                let ids = entries
                    .iter()
                    .map(|entry| entry.id().to_string())
                    .collect::<Vec<_>>();
                write_result(
                    output,
                    &entries,
                    format_args!("{} backups\n{}", entries.len(), ids.join("\n")),
                )
            }
            BackupCommand::Verify { bundle } => {
                let verified = backup::verify(&bundle)?;
                write_result(
                    output,
                    &verified,
                    format_args!("Backup {} verified", verified.id()),
                )
            }
            BackupCommand::Restore { bundle, yes } => {
                let config = DeploymentConfig::load(root)?;
                let restored = backup::restore(&config, root, &bundle, yes)?;
                write_result(
                    output,
                    &restored,
                    format_args!("Backup {} restored", restored.id()),
                )
            }
        },
        Command::Update {
            command:
                UpdateCommand::PlanComponent {
                    input,
                    expected_plan_sha256,
                },
        } => {
            let config = DeploymentConfig::load(root)?;
            let (base, candidate) = input.verify(&input.candidate.policy()?)?;
            let result = update::plan_component(
                &config,
                root,
                (&base, &input.base_bundle),
                (&candidate, &input.bundle),
                &input.selection(),
                &client_version()?,
            )?;
            if expected_plan_sha256.is_some_and(|expected| expected != result.plan_sha256) {
                return Err(ReleaseError::StaleComponentPlan.into());
            }
            write_result(
                output,
                &result,
                format_args!(
                    "Development override for {}: {} changed image(s); plan SHA-256 {}",
                    input.image_role,
                    result.plan.changed_image_count(),
                    result.plan_sha256,
                ),
            )
        }
        Command::Update {
            command:
                UpdateCommand::Install {
                    source_manifest,
                    source_signature,
                    release,
                    yes,
                    dry_run,
                },
        } => {
            let config = DeploymentConfig::load(root)?;
            if config.profile() != Profile::Development {
                return Err(InstallError::UnsupportedProfile.into());
            }
            let policy = release.policy()?;
            let source =
                read_verified(source_manifest, source_signature, &policy, config.channel())?;
            let target = read_verified(
                release.manifest,
                release.signature,
                &policy,
                config.channel(),
            )?;
            let result = update::apply(
                &config,
                root,
                &source,
                &target,
                &client_version()?,
                yes,
                dry_run,
            )?;
            write_result(
                output,
                &result,
                format_args!("{}: {}", result.action, result.platform_version),
            )
        }
        Command::Update {
            command: UpdateCommand::Recover { yes },
        } => {
            let config = DeploymentConfig::load(root)?;
            let result = update::recover(&config, root, yes)?;
            write_result(
                output,
                &result,
                format_args!("Recovered {}", result.platform_version),
            )
        }
        Command::Update {
            command: UpdateCommand::Status { recovery },
        } => {
            let config = DeploymentConfig::load(root)?;
            if recovery {
                let state = update::recovery_status(&config, root)?;
                let message = state.as_ref().map_or_else(
                    || "No update recovery marker found".to_owned(),
                    |state| {
                        format!(
                            "Update recovery marker found; recorded release: {}",
                            state.platform_version
                        )
                    },
                );
                return write_result(output, &state, format_args!("{message}"));
            }
            let state = update::status(&config, root)?;
            let message = state.as_ref().map_or(
                "No download attempt recorded",
                update::DownloadState::description,
            );
            write_result(output, &state, format_args!("{message}"))
        }
        Command::Update {
            command: UpdateCommand::Download { release, dry_run },
        } => {
            let config = DeploymentConfig::load(root)?;
            if config.profile() != Profile::Development {
                return Err(InstallError::UnsupportedProfile.into());
            }
            let manifest = release.verify(config.channel())?;
            let result = update::download(&config, root, &manifest, &client_version()?, dry_run)?;
            write_result(
                output,
                &result,
                format_args!("{} {}", result.action.description(), result.plan.to),
            )
        }
        Command::Update {
            command: UpdateCommand::Plan { from, release },
        } => {
            let config = DeploymentConfig::load(root)?;
            let manifest = release.verify(config.channel())?;
            let plan = manifest.plan_update(
                config.channel(),
                &client_version()?,
                &from,
                Architecture::current()?,
            )?;
            write_result(
                output,
                &plan,
                format_args!(
                    "{}: {} -> {} ({})",
                    plan.change.description(),
                    plan.from,
                    plan.to,
                    plan.channel.as_str(),
                ),
            )
        }
        Command::Release {
            command: ReleaseCommand::Verify { release, channel },
        } => {
            let manifest = release.verify(channel)?;
            if manifest.has_scoped_alpha_profile() {
                return Err(ReleaseError::InvalidBundle("explicit alpha profile required").into());
            }
            let summary = manifest.summary();
            write_result(
                output,
                &serde_json::json!({
                    "release": &summary,
                    "manifest_sha256": manifest.manifest_sha256(),
                }),
                format_args!(
                    "Verified release: {} ({}; SHA-256 {})",
                    summary.platform_version,
                    summary.channel.as_str(),
                    manifest.manifest_sha256(),
                ),
            )
        }
        Command::Release {
            command:
                ReleaseCommand::VerifyBundle {
                    release,
                    bundle,
                    compose_output,
                    operator_config,
                    restricted_development_alpha,
                    domain_alpha_rehearsal,
                    domain_alpha_private,
                    alpha3_restricted_private,
                },
        } => {
            let manifest = release.verify(Channel::Nightly)?;
            let version = client_version()?;
            let verified = if restricted_development_alpha {
                manifest.configure_restricted_development_alpha(
                    &bundle,
                    &version,
                    operator_config.as_deref(),
                )?
            } else if alpha3_restricted_private {
                manifest.configure_alpha3_private(&bundle, &version, operator_config.as_deref())?
            } else if domain_alpha_rehearsal || domain_alpha_private {
                manifest.configure_domain_alpha(
                    &bundle,
                    &version,
                    operator_config.as_deref(),
                    domain_alpha_private,
                )?
            } else {
                manifest.configure_alpha_bundle(&bundle, &version, operator_config.as_deref())?
            };
            if let Some(path) = compose_output {
                write_compose_snapshot(&path, &verified.compose)?;
            }
            write_result(
                output,
                &serde_json::json!({
                    "release": manifest.summary(),
                    "manifest_sha256": manifest.manifest_sha256(),
                    "minimum_free_bytes": verified.minimum_free_bytes,
                }),
                format_args!(
                    "Verified alpha bundle: {} (manifest SHA-256 {})",
                    manifest.summary().platform_version,
                    manifest.manifest_sha256(),
                ),
            )
        }
        Command::Release {
            command:
                ReleaseCommand::Validate {
                    manifest,
                    sha256,
                    signature,
                    public_key,
                    channel,
                    from,
                },
        } => {
            let input = File::open(manifest).map_err(|error| CliError::Open(error.kind()))?;
            let signature = signature
                .zip(public_key)
                .map(|(path, key)| read_signature(path, &key))
                .transpose()?;
            let manifest = Manifest::read(input, sha256.as_deref(), signature.as_ref())?;
            manifest.check_selection(channel, &client_version()?, from.as_ref())?;
            let digest_checked = sha256.is_some();
            let signature_checked = signature.is_some();
            let summary = manifest.summary();
            write_result(
                output,
                &serde_json::json!({
                    "release": &summary,
                    "digest_checked": digest_checked,
                    "signature_checked": signature_checked,
                }),
                format_args!(
                    "Valid release manifest: {} ({}, {} images; digest {}; signature {})",
                    summary.platform_version,
                    summary.channel.as_str(),
                    summary.images,
                    if digest_checked {
                        "matched"
                    } else {
                        "not checked"
                    },
                    if signature_checked {
                        "verified"
                    } else {
                        "not checked"
                    }
                ),
            )
        }
    }
}

fn write_compose_snapshot(path: &std::path::Path, snapshot: &[u8]) -> Result<(), CliError> {
    let parent = path
        .parent()
        .filter(|parent| !parent.as_os_str().is_empty())
        .unwrap_or_else(|| std::path::Path::new("."));
    let mut temporary = tempfile::NamedTempFile::new_in(parent).map_err(|_| CliError::Output)?;
    temporary
        .write_all(snapshot)
        .map_err(|_| CliError::Output)?;
    temporary
        .persist_noclobber(path)
        .map_err(|_| CliError::Output)?;
    Ok(())
}

fn read_signature(path: PathBuf, public_key: &str) -> Result<SignatureCheck, CliError> {
    let file = File::open(path).map_err(|error| CliError::OpenSignature(error.kind()))?;
    Ok(SignatureCheck::read(public_key, file)?)
}

fn client_version() -> Result<Version, CliError> {
    Version::parse(VERSION).map_err(|_| CliError::Version)
}

fn run_alpha_component(
    root: &std::path::Path,
    output: Output,
    input: AlphaComponentInput,
    action: component::Action<'_>,
) -> Result<(), CliError> {
    let config = DeploymentConfig::load(root)?;
    if config.profile() != Profile::Development || config.channel() != Channel::Nightly {
        return Err(BaselineError::InvalidTarget.into());
    }
    let (prior_paths, remainder) = input.prior_override.as_chunks::<3>();
    if !remainder.is_empty() || prior_paths.len() > component::MAX_OVERRIDES {
        return Err(BaselineError::Conflict.into());
    }
    let policy = input.component.candidate.policy()?;
    let (base, candidate) = input.component.verify(&policy)?;
    let prior = prior_paths
        .iter()
        .map(|[manifest, signature, bundle]| {
            Ok((
                read_verified(manifest, signature, &policy, Channel::Nightly)?,
                bundle.as_path(),
            ))
        })
        .collect::<Result<Vec<_>, CliError>>()?;
    let result = component::execute(
        root,
        component::ComponentInputs {
            base: alpha::Inputs {
                project: &input.project,
                manifest: &base,
                bundle: &input.component.base_bundle,
                operator_config: input.operator_config.as_deref(),
                client_version: &client_version()?,
            },
            candidate: &candidate,
            candidate_bundle: &input.component.bundle,
            selection: input.component.selection(),
            prior: &prior,
        },
        action,
    )?;
    let message = match &result {
        component::Outcome::Plan {
            plan_sha256,
            pull_required,
            ..
        } => {
            format!("Fixture component plan SHA-256 {plan_sha256} (pull required: {pull_required})")
        }
        component::Outcome::NoChange => {
            "The approved fixture digest is already installed".to_owned()
        }
        component::Outcome::Applied => "Applied and verified the fixture override".to_owned(),
        component::Outcome::Recovered => "Verified the restored fixture digest".to_owned(),
    };
    write_result(output, &result, format_args!("{message}"))
}

fn read_verified(
    manifest: impl AsRef<std::path::Path>,
    signature: impl AsRef<std::path::Path>,
    policy: &TrustPolicy,
    channel: Channel,
) -> Result<VerifiedManifest, CliError> {
    let signature = File::open(signature).map_err(|error| CliError::OpenSignature(error.kind()))?;
    let input = File::open(manifest).map_err(|error| CliError::Open(error.kind()))?;
    Ok(VerifiedManifest::read(input, signature, policy, channel)?)
}

fn write_result(
    output: Output,
    json: &impl Serialize,
    text: std::fmt::Arguments<'_>,
) -> Result<(), CliError> {
    use std::io::Write;
    let mut stdout = io::stdout().lock();
    match output {
        Output::Text => writeln!(stdout, "{text}").map_err(|_| CliError::Output),
        Output::Json => {
            serde_json::to_writer(&mut stdout, json).map_err(|_| CliError::Output)?;
            writeln!(stdout).map_err(|_| CliError::Output)
        }
    }
}
