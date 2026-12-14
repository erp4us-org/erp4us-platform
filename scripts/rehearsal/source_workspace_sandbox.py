"""Adapt the disposable joined rehearsal to a daemon without host bind mounts."""

from contextlib import contextmanager, ExitStack
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import socketserver
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread


FIXTURE_IMAGE = "busybox@sha256:66a6306db78bf2dbf3487f293aa8d6990d8e506fdffab9cc43fe422becf886e4"
FIXTURE_VOLUME = "sandbox-fixtures"
ACCESS_SERVICE = "sandbox-access"
IDENTITY_START_TIMEOUT = 180
CONTAINER_OPTIONS = {
    "image": FIXTURE_IMAGE,
    "platform": "linux/amd64",
    "read_only": True,
    "cap_drop": ["ALL"],
    "security_opt": ["no-new-privileges:true"],
}


class SandboxWorkspace:
    def __init__(self, work, env):
        self.work = work.resolve()
        self.project = env["COMPOSE_PROJECT_NAME"]
        self.volume = f"{self.project}_{FIXTURE_VOLUME}"
        self.staged = set()

    def render(self, compose, phase, model, env):
        """Compile a rendered Compose model; retain ports only for local forwarding."""
        networks = model["networks"]
        volumes = model.setdefault("volumes", {})
        services = model["services"]
        project_resources = [*networks.items(), *volumes.items()]
        if (set(networks) - {"default", "ingress", "document-objects"}
                or any(network.get("driver", "bridge") != "bridge" for network in networks.values())
                or any(volume.get("driver", "local") != "local" for volume in volumes.values())
                or any(resource.get("external") or resource.get("driver_opts")
                       or resource["name"] != f"{self.project}_{name}"
                       for name, resource in project_resources)
                or model.get("secrets") or model.get("configs")
                or ACCESS_SERVICE in services or FIXTURE_VOLUME in volumes):
            raise RuntimeError("The sandbox rehearsal requires project-owned networks and volumes")
        for network in networks.values():
            network["internal"] = True
        volumes[FIXTURE_VOLUME] = {"name": self.volume}
        ports = {}
        access_networks = set()
        fixtures = {}
        for name, service in services.items():
            mode = service.get("network_mode", "")
            if service.get("privileged") or (mode and not mode.startswith("service:")):
                raise RuntimeError(f"Unexpected runtime isolation for {name}")
            if name == "preview-identity":
                # The rootless daemon may report more memory than the job can use.
                service["environment"]["JAVA_OPTS_KC_HEAP"] = "-Xms64m -Xmx512m"
            for port in service.pop("ports", []):
                local = int(port["published"])
                if (port.get("host_ip") != "127.0.0.1" or port.get("protocol", "tcp") != "tcp"
                        or local in ports):
                    raise RuntimeError(f"Unexpected sandbox forwarding port for {name}")
                ports[local] = (name, str(port["target"]))
                access_networks.update(service.get("networks", {}))
            for mount in service.get("volumes", []):
                if mount["type"] != "bind":
                    continue
                source = self.work.joinpath(mount["source"]).resolve()
                if source.is_relative_to(self.work):
                    fixture_path = str(source.relative_to(self.work))
                elif (source.parent == Path(__file__).resolve().parent and source.suffix in (".conf", ".sh")
                      and mount.get("read_only")):
                    fixture_path = f"rehearsal/{source.name}"
                else:
                    raise RuntimeError(f"Unexpected sandbox fixture input for {name}")
                key = sha256(fixture_path.encode()).hexdigest()[:24]
                fixtures[key] = source
                target, read_only = mount["target"], mount.get("read_only", False)
                mount.clear()
                mount.update(type="volume", source=FIXTURE_VOLUME, target=target, read_only=read_only,
                             volume={"nocopy": True, "subpath": key})
        services[ACCESS_SERVICE] = {
            **CONTAINER_OPTIONS, "user": "10001:10001", "command": ["sleep", "infinity"],
            "networks": sorted(access_networks),
        }
        # Compose reparses the resolved model. Preserve literal dollar signs.
        path = self.work / f"sandbox-{phase}.json"
        path.touch(mode=0o600, exist_ok=False)
        path.write_text(json.dumps(model).replace("$", "$$"), encoding="utf-8")
        command = [*compose[:compose.index("--env-file")], "--env-file", "/dev/null", "-f", str(path)]
        subprocess.run([*command, "--profile", "*", "config", "--quiet"], env=env, check=True, timeout=30)
        return command, ports, fixtures

    def stage(self, fixtures, env, *, pending=()):
        """Copy only fixture mount inputs; late JWKS follows Keycloak discovery."""
        missing = {key: path for key, path in fixtures.items() if key not in self.staged and path not in pending}
        if not missing:
            return
        for path in missing.values():
            if not (path.is_dir() or path.is_file()):
                raise RuntimeError(f"Missing sandbox fixture input: {path.name}")
        subprocess.run(
            ["docker", "volume", "create", "--label", f"com.docker.compose.project={self.project}",
             "--label", f"com.docker.compose.volume={FIXTURE_VOLUME}", self.volume],
            env=env, stdout=subprocess.DEVNULL, check=True, timeout=30,
        )
        container = subprocess.check_output(
            ["docker", "create", "--network", "none", "--read-only", "--cap-drop", "ALL",
             "--security-opt", "no-new-privileges:true", "--platform", "linux/amd64",
             "--mount", f"type=volume,source={self.volume},target=/fixtures",
             FIXTURE_IMAGE, "true"], env=env, text=True, timeout=60,
        ).strip()
        try:
            with TemporaryDirectory(dir=self.work) as copy:
                for key, path in missing.items():
                    # Checkouts can have a private umask. Public fixtures must
                    # still be readable after services drop to their own UID.
                    if path.is_file() and (path.parent == Path(__file__).resolve().parent
                                           or path.is_relative_to(self.work / "erp4us/infrastructure/compose")
                                           or path.is_relative_to(self.work / "erp4us/contracts/examples")):
                        public_file = Path(copy) / key
                        shutil.copyfile(path, public_file)
                        public_file.chmod((path.stat().st_mode & 0o777) | 0o444)
                        path = public_file
                    subprocess.run(["docker", "cp", str(path), f"{container}:/fixtures/{key}"],
                                   env=env, check=True, timeout=30)
                    self.staged.add(key)
        finally:
            subprocess.run(["docker", "rm", container], env=env, stdout=subprocess.DEVNULL,
                           check=True, timeout=30)


@contextmanager
def forward_loopback(compose, ports, env):
    """Keep normal TLS names and redirect URIs, with zero daemon-published ports."""
    subprocess.run([*compose, "up", "-d", "--no-build", ACCESS_SERVICE], env=env, check=True, timeout=60)
    container = subprocess.check_output([*compose, "ps", "-q", ACCESS_SERVICE],
                                        env=env, text=True, timeout=15).strip()
    if not re.fullmatch(r"[a-f0-9]{12,64}", container):
        raise RuntimeError("Expected one private sandbox forwarding container")

    class ForwardRequest(socketserver.BaseRequestHandler):
        def handle(self):
            service, port = ports[self.server.server_address[1]]
            with subprocess.Popen(
                ["docker", "exec", "-i", container, "nc", "-w", "30", service, port],
                env=env, stdin=self.request, stdout=self.request, stderr=subprocess.DEVNULL,
            ) as transport:
                try:
                    transport.wait(timeout=120)
                except subprocess.TimeoutExpired:
                    transport.kill()

    class LoopbackServer(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    with ExitStack() as listeners:
        for port in ports:
            server = listeners.enter_context(LoopbackServer(("127.0.0.1", port), ForwardRequest))
            Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
            listeners.callback(server.shutdown)
        yield
