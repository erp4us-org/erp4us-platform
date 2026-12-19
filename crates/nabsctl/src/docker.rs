//! Local Docker access: the `doctor` probe and bounded child processes.

use std::{
    io,
    process::{Child, Command, Stdio},
    thread::sleep,
    time::{Duration, Instant},
};

use thiserror::Error;

const LOCAL_HOST: &str = "unix:///var/run/docker.sock";
const PROBE_TIMEOUT: Duration = Duration::from_secs(5);

#[derive(Debug, Error)]
pub enum ProbeError {
    #[error("Docker is not installed or is not on PATH")]
    DockerMissing,
    #[error("the Docker Compose plugin is not available")]
    ComposeUnavailable,
    #[error("the local Docker daemon at /var/run/docker.sock is not reachable")]
    DaemonUnavailable,
    #[error("Docker did not answer in time")]
    Timeout,
    #[error("cannot run Docker ({0})")]
    Io(io::ErrorKind),
}

/// Check tooling and access, not whether an ERP stack is installed or healthy.
pub fn probe_local() -> Result<(), ProbeError> {
    if !probe(&["compose", "version", "--short"])? {
        return Err(ProbeError::ComposeUnavailable);
    }
    if !probe(&[
        "--host",
        LOCAL_HOST,
        "version",
        "--format",
        "{{.Server.Version}}",
    ])? {
        return Err(ProbeError::DaemonUnavailable);
    }
    Ok(())
}

fn probe(args: &[&str]) -> Result<bool, ProbeError> {
    let mut command = Command::new("docker");
    command
        .env_remove("DOCKER_CONTEXT")
        .env_remove("DOCKER_HOST")
        .env_remove("DOCKER_TLS_VERIFY")
        .env_remove("DOCKER_CERT_PATH")
        .args(args);
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        command.process_group(0);
    }
    let mut child = command
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|error| match error.kind() {
            io::ErrorKind::NotFound => ProbeError::DockerMissing,
            kind => ProbeError::Io(kind),
        })?;
    let started = Instant::now();
    loop {
        match child.try_wait() {
            Ok(Some(status)) => return Ok(status.success()),
            Ok(None) if started.elapsed() < PROBE_TIMEOUT => sleep(Duration::from_millis(25)),
            Ok(None) => {
                kill_process_group(&mut child).map_err(|error| ProbeError::Io(error.kind()))?;
                let _ = child.wait();
                return Err(ProbeError::Timeout);
            }
            Err(error) => return Err(ProbeError::Io(error.kind())),
        }
    }
}

/// Stop a child started in its own process group, with everything it started.
#[cfg(unix)]
pub(crate) fn kill_process_group(child: &mut Child) -> io::Result<()> {
    use rustix::process::{Pid, Signal, kill_process_group};

    let raw = i32::try_from(child.id()).map_err(|_| io::ErrorKind::InvalidInput)?;
    let pid = Pid::from_raw(raw).ok_or(io::ErrorKind::InvalidInput)?;
    match kill_process_group(pid, Signal::KILL) {
        Ok(()) | Err(rustix::io::Errno::SRCH) => Ok(()),
        Err(error) => Err(error.into()),
    }
}

#[cfg(not(unix))]
pub(crate) fn kill_process_group(child: &mut Child) -> io::Result<()> {
    child.kill()
}
