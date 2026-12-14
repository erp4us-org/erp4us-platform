#!/usr/bin/env python3
"""Publish sanitized diagnostics for one disposable project on the local Docker host."""

import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import selectors
import signal
import subprocess
import time
from uuid import uuid4


SERVICES = ("master-data", "manufacturing", "article-relay")
STATES = {"running": "present_running", "exited": "present_exited"}
DIAGNOSTICS = {
    "manufacturing": {
        b"erp4us-diagnostic-v1 manufacturing_listening": ("info", "manufacturing_listening"),
        b"erp4us-diagnostic-v1 plan_read_unavailable": ("error", "plan_read_unavailable"),
    },
    "article-relay": {
        b"erp4us-diagnostic-v1 relay_connected": ("info", "relay_connected"),
        b"erp4us-diagnostic-v1 relay_delivery_delayed": ("warning", "relay_delivery_delayed"),
    },
}
POLL_SECONDS = 5
DAY_MS = 24 * 60 * 60 * 1000
ARTIFACT_BYTES = 5 * 1024 * 1024
MAX_LOG_LINES = 2000
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
STAMP = re.compile(rb"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z")
PROJECT = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")
FORMAT = ('{{.ID}}\t{{.Label "com.docker.compose.project"}}'
          '\t{{.Label "com.docker.compose.service"}}'
          '\t{{.Label "com.docker.compose.oneoff"}}\t{{.State}}')
SERVICE = re.compile(r"[a-z0-9][a-z0-9_.-]{0,62}")
CONTAINER_ID = re.compile(r"[a-f0-9]{64}")
DIGEST = re.compile(r"sha256:[a-f0-9]{64}")
IMAGE_REF = re.compile(
    r"(?:[a-z0-9.-]+(?::[0-9]{1,5})?/)?"
    r"(?:[a-z0-9]+(?:[._-]+[a-z0-9]+)*/)*[a-z0-9]+(?:[._-]+[a-z0-9]+)*"
    r"(?::[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127})?(?:@sha256:[a-f0-9]{64})?"
)
REPLICA = re.compile(r"[1-9][0-9]{0,5}")
RUNTIME_STATES = {"created", "running", "paused", "restarting", "removing", "exited", "dead"}
MAX_SERVICES = 64
MAX_CONTAINERS = 128
FRESH_MS = 30_000
REPLICA_FORMAT = FORMAT + '\t{{.Label "com.docker.compose.container-number"}}'
# Do not project environment, process arguments, mount paths or arbitrary labels.
INSPECT_FORMAT = ('{{.State.Status}}\t{{.State.StartedAt}}\t{{.RestartCount}}\t'
                  '{{json .Config.Image}}\t{{.Image}}\t'
                  '{{range .Mounts}}{{if eq .Type "volume"}}v{{end}}{{end}}')


class ObservationFailed(Exception):
    """A Docker query could not deliver a complete bounded observation."""


def local_host():
    # Accept a host-local socket only (the disposable CI engine has its own).
    host = os.getenv("DOCKER_HOST", "unix:///var/run/docker.sock")
    if not host.startswith("unix:///"):
        raise ObservationFailed
    return host


def docker(args, byte_limit, *, logs=False, deadline=None):
    return bounded_command(["docker", "--host", local_host(), *args], byte_limit,
                           merge_stderr=logs, deadline=deadline)


def bounded_command(args, byte_limit, *, merge_stderr=False, deadline=None):
    deadline = min(deadline if deadline is not None else float("inf"), time.monotonic() + 3)
    if deadline <= time.monotonic():
        raise ObservationFailed
    # Raw output stays in bounded memory, including stderr from container logs.
    with subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if merge_stderr else subprocess.DEVNULL,
        env={key: value for key, value in os.environ.items()
              if key not in {"DOCKER_CONTEXT", "DOCKER_HOST", "DOCKER_TLS", "DOCKER_TLS_VERIFY"}},
    ) as process:
        data = bytearray()
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise ObservationFailed
                    chunk = os.read(process.stdout.fileno(), min(65536, byte_limit + 1 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data) > byte_limit:
                        raise ObservationFailed
            if process.wait(timeout=max(0, deadline - time.monotonic())) != 0:
                raise ObservationFailed
        except subprocess.TimeoutExpired as error:
            raise ObservationFailed from error
        finally:
            if process.poll() is None:
                process.kill()
    return bytes(data)


def inventory(project):
    output = docker(["ps", "--all", "--no-trunc", "--filter",
                     f"label=com.docker.compose.project={project}", "--format", FORMAT], 65536)
    services = dict.fromkeys(SERVICES, "absent")
    containers = {}
    for line in output.decode("utf-8").splitlines():
        identifier, source, service, oneoff, state = line.split("\t")
        if source != project or service not in services or oneoff.lower() == "true":
            continue
        if (oneoff.lower() != "false" or service in containers
                or not re.fullmatch(r"[a-f0-9]{64}", identifier) or state not in STATES):
            raise ObservationFailed
        containers[service] = identifier
        services[service] = STATES[state]
    return services, containers


def timestamp_ms(stamp):
    if STAMP.fullmatch(stamp) is None:
        raise ValueError("Invalid Engine timestamp")
    return (datetime.fromisoformat(stamp.decode("ascii")) - EPOCH) // timedelta(milliseconds=1)


def now_ms():
    return time.time_ns() // 1_000_000


def configured_inventory(project, services, deadline):
    output = docker(["ps", "--all", "--no-trunc", "--filter",
                     f"label=com.docker.compose.project={project}",
                     "--format", REPLICA_FORMAT], 65536, deadline=deadline)
    sources = {service: {} for service in services}
    ambiguous = set()
    for line in output.decode("utf-8").splitlines():
        identifier, owner, service, oneoff, _, replica = line.split("\t")
        if owner != project or service not in sources or oneoff.lower() == "true":
            continue
        if (oneoff.lower() != "false" or not CONTAINER_ID.fullmatch(identifier)
                or not REPLICA.fullmatch(replica) or int(replica) in sources[service]):
            ambiguous.add(service)
            continue
        sources[service][int(replica)] = identifier
    if sum(map(len, sources.values())) > MAX_CONTAINERS:
        raise ObservationFailed
    return {service: None if service in ambiguous else replicas
            for service, replicas in sources.items()}


def measure(state, value=None):
    return {"state": state, "value": value}


def count(value):
    # Keep integer counters exact in consumers using JSON numbers/IEEE doubles.
    return value if type(value) is int and 0 <= value <= 2**53 - 1 else None


def measured_count(value):
    value = count(value)
    return measure("available", value) if value is not None else measure("unavailable")


def cpu_percent(sample):
    current = sample.get("cpu_stats") or {}
    previous = sample.get("precpu_stats") or {}
    usage = current.get("cpu_usage") or {}
    cpus = count(current.get("online_cpus")) or len(usage.get("percpu_usage") or [])
    # The Engine counters themselves can exceed the exact JSON number range;
    # do the subtraction on Python integers before projecting the result.
    counters = [usage.get("total_usage"), (previous.get("cpu_usage") or {}).get("total_usage"),
                current.get("system_cpu_usage"), previous.get("system_cpu_usage")]
    if not cpus or any(type(value) is not int or not 0 <= value < 2**64 for value in counters):
        return measure("unavailable")
    total, previous_total, system, previous_system = counters
    if system <= previous_system or previous_system == 0 or total < previous_total:
        return measure("unavailable")
    return measure("available", round(100 * cpus * (total - previous_total) / (system - previous_system), 2))


def resource_metrics(identifier, deadline):
    # An ID-specific Engine request avoids the CLI's rendered units and
    # placeholder zeros. curl applies a total deadline even for a slow response.
    response = bounded_command(
        ["curl", "-q", "--fail", "--silent", "--noproxy", "*", "--max-time", "3",
         "--unix-socket", local_host()[len("unix://"):],
         f"http://localhost/containers/{identifier}/stats?stream=false"],
        256 * 1024, deadline=deadline,
    )
    sample = json.loads(response)
    if sample.get("id") != identifier:
        raise ObservationFailed
    sampled_at = timestamp_ms(sample["read"].encode("ascii"))
    previous_at = timestamp_ms(sample["preread"].encode("ascii"))
    memory = sample.get("memory_stats") or {}
    usage = count(memory.get("usage"))
    stats = memory.get("stats") or {}
    # Docker's Linux working-set convention for cgroup v1 and v2.
    cache = count(stats.get("total_inactive_file", stats.get("inactive_file")))
    working_set = usage - cache if usage is not None and cache is not None and cache <= usage else None
    return sampled_at, previous_at, cpu_percent(sample), measured_count(working_set), measured_count(memory.get("limit"))


def observe_instance(replica, identifier, deadline, writable_size):
    inspected_at = now_ms()
    state, started, restarts, image, image_id, volumes = docker(
        ["container", "inspect", "--format", INSPECT_FORMAT, identifier], 4096,
        deadline=deadline,
    ).decode("ascii").removesuffix("\n").split("\t")
    if not re.fullmatch(r"v{0,256}", volumes):
        raise ObservationFailed
    started = timestamp_ms(started.encode("ascii"))
    started = started if 0 < started <= inspected_at else None
    state = state if state in RUNTIME_STATES else "unsupported"
    ref = json.loads(image)
    ref = ref if isinstance(ref, str) and len(ref) <= 255 and IMAGE_REF.fullmatch(ref) else None
    metric_state = {"exited": "exited", "dead": "exited", "unsupported": "unsupported"}.get(state, "unavailable")
    cpu = memory = limit = measure(metric_state)
    sampled_at = None
    if state == "running":
        try:
            stamp, previous, cpu_sample, memory_sample, limit_sample = resource_metrics(identifier, deadline)
            # Do not join samples from a previous run of the same container.
            if started is not None and started <= stamp <= now_ms():
                sampled_at, memory, limit = stamp, memory_sample, limit_sample
                if started <= previous < stamp:
                    cpu = cpu_sample
        except (ObservationFailed, OSError, ValueError, TypeError, AttributeError, KeyError):
            pass
    size = measure("unsupported")
    if writable_size:
        try:
            raw_size = docker(["container", "inspect", "--size", "--format", "{{json .SizeRw}}", identifier],
                              128, deadline=deadline)
            size = measured_count(json.loads(raw_size))
        except (ObservationFailed, OSError, ValueError):
            size = measure("unavailable")
    return {
        "replica": replica, "state": state, "observed_at_unix_ms": inspected_at,
        "started_at_unix_ms": started,
        "uptime_ms": (inspected_at - started) if state == "running" and started is not None else None,
        "restart_count": measured_count(int(restarts)),
        "configured_image": ref, "image_config_digest": image_id if DIGEST.fullmatch(image_id) else None,
        "metrics_at_unix_ms": sampled_at, "cpu_percent": cpu, "memory_bytes": memory,
        "memory_limit_bytes": limit, "writable_layer_bytes": size,
        "volume_mount_count": len(volumes), "volume_used_bytes": measure("unsupported"),
    }


def observe_service(replicas, deadline, writable_size):
    if replicas is None:
        return {"state": "unavailable", "instances": []}
    instances = []
    for replica, identifier in sorted(replicas.items()):
        try:
            instances.append(observe_instance(replica, identifier, deadline, writable_size))
        except (ObservationFailed, OSError, ValueError):
            instances.append({"replica": replica, "state": "unavailable"})
    return {"state": "present" if replicas else "absent", "instances": instances}


def runtime_inventory(project, services, writable_size):
    now = now_ms()
    deadline = time.monotonic() + 12
    report = {"version": 2, "project": project, "state": "unavailable",
              "observed_at_unix_ms": None, "expires_at_unix_ms": None, "services": None}
    try:
        sources = configured_inventory(project, services, deadline)
    except (ObservationFailed, OSError, ValueError):
        return report, None
    with ThreadPoolExecutor(max_workers=8) as pool:
        samples = {service: pool.submit(observe_service, replicas, deadline, writable_size)
                   for service, replicas in sources.items()}
        report.update(state="fresh", observed_at_unix_ms=now, expires_at_unix_ms=now + FRESH_MS,
                      services={service: sample.result() for service, sample in samples.items()})
    return report, sources


def wire_time(ms):
    return (EPOCH + timedelta(milliseconds=ms)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def diagnostic(service, line, since, until):
    if len(line) > 160:
        return None
    stamp, _, message = line.partition(b" ")
    event = DIAGNOSTICS[service].get(message)
    if event is None or STAMP.fullmatch(stamp) is None:
        return None
    try:
        ms = (datetime.fromisoformat(stamp.decode("ascii")) - EPOCH) // timedelta(milliseconds=1)
    except ValueError:
        return None
    if not since <= ms < until:
        return None
    severity, code = event
    return {"observed_at_unix_ms": ms, "service": service, "severity": severity, "code": code}


def new_records(containers, since, until):
    records = []
    for service in DIAGNOSTICS.keys() & containers.keys():
        output = docker(["logs", "--timestamps", "--since", wire_time(max(0, since - 1)),
                         "--until", wire_time(until),
                         containers[service]], 2 * 1024 * 1024, logs=True)
        lines = output.removesuffix(b"\n").split(b"\n")
        if len(lines) > MAX_LOG_LINES:
            raise ObservationFailed
        records.extend(record for line in lines if (record := diagnostic(service, line, since, until)))
    return sorted(records, key=lambda record: (record["observed_at_unix_ms"], record["service"]))


def snapshot(project):
    """Return one allowlisted runtime/log observation for rehearsal evidence."""
    now = time.time_ns() // 1_000_000
    services, containers = inventory(project)
    records = new_records(containers, max(0, now - DAY_MS), now)
    return {"observed_at_unix_ms": now, "services": services, "records": records}


def encode(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode("ascii")


class Window:
    def __init__(self):
        self.generation = uuid4().hex
        self.first = 0
        self.records = deque()
        self.record_bytes = 0

    def add(self, records, now):
        for record in records:
            encoded = encode(record)
            self.records.append((record["observed_at_unix_ms"], encoded))
            self.record_bytes += len(encoded) + 1
        # Reserve enough room for the fixed artifact metadata, along with separators.
        while self.records and (self.records[0][0] <= now - DAY_MS
                                or self.record_bytes > ARTIFACT_BYTES - 1024):
            _, expired = self.records.popleft()
            self.record_bytes -= len(expired) + 1
            self.first += 1

    def encode(self):
        # The beginning of any retained generation is an explicit history boundary.
        metadata = encode({"generation": self.generation, "first": self.first})
        records = b",".join(encoded for _, encoded in self.records)
        return metadata[:-1] + b',"records":[' + records + b"]}"


def publish(directory, project, now, services, window):
    metadata = encode({"version": 1, "project": project,
                       "observed_at_unix_ms": now, "services": services})
    payload = metadata[:-1] + b',"logs":' + (window.encode() if window else b"null") + b"}"
    if len(payload) > ARTIFACT_BYTES:
        raise ObservationFailed
    pending = directory / "observation.next"
    pending.unlink(missing_ok=True)
    with pending.open("xb") as file:
        file.write(payload)
        file.flush()
        os.fchmod(file.fileno(), 0o444)
    pending.replace(directory / "observation-v1.json")


def observe(directory, project):
    previous = None
    previous_containers = {}
    window = Window()
    while True:
        now = time.time_ns() // 1_000_000
        since = max(0, now - DAY_MS) if previous is None else previous
        if previous is not None and not 0 < now - previous < 30_000:
            window = Window()
            since = now
        services = None
        try:
            services, containers = inventory(project)
            # A removed or replaced source may have uncollected entries. Never bridge it.
            if any(containers.get(name) != identifier for name, identifier in previous_containers.items()
                   if name in DIAGNOSTICS):
                window = Window()
            previous_containers = containers
            window.add(new_records(containers, since, now), now)
        except (ObservationFailed, OSError, ValueError):
            publish(directory, project, now, services, None)
            window = Window()
        else:
            publish(directory, project, now, services, window)
        previous = now
        time.sleep(POLL_SECONDS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--service", action="append", default=[],
                        help="include an operator-configured service in v2 (repeatable)")
    parser.add_argument("--writable-layer-size", action="store_true",
                        help="opt in to Docker writable-layer size queries for v2")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--directory", type=Path)
    mode.add_argument("--snapshot", action="store_true", help="print one redacted observation")
    args = parser.parse_args()
    if not PROJECT.fullmatch(args.project) or args.project in {"erp4us", "erp4us-preview"}:
        parser.error("Select a named disposable Compose project")
    if (len(args.service) > MAX_SERVICES or len(set(args.service)) != len(args.service)
            or any(not SERVICE.fullmatch(service) for service in args.service)):
        parser.error("Select up to 64 distinct configured service names")
    if args.writable_layer_size and not args.service:
        parser.error("--writable-layer-size requires configured services")
    if args.service and not args.snapshot:
        parser.error("Configured service inventory currently requires --snapshot")
    if args.snapshot:
        if args.service:
            report, _ = runtime_inventory(args.project, sorted(args.service), args.writable_layer_size)
            print(encode(report).decode("ascii"))
            return
        try:
            print(encode(snapshot(args.project)).decode("ascii"))
        except (ObservationFailed, OSError, ValueError):
            parser.exit(1, "Observer cannot collect a bounded snapshot\n")
        return
    directory = args.directory
    try:
        metadata = directory.lstat()
        if (directory.is_symlink() or not directory.is_dir()
                or metadata.st_uid != os.getuid() or metadata.st_mode & 0o022):
            parser.error("Use a dedicated operator-owned directory not writable by other users")
        descriptor = os.open(directory / ".observer.lock",
                             os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # Treat an orderly process stop like Ctrl-C. An abrupt stop instead
            # leaves the last atomic report for Diagnostics to expire.
            signal.signal(signal.SIGTERM, stop)
            try:
                observe(directory, args.project)
            finally:
                (directory / "observation.next").unlink(missing_ok=True)
                (directory / "observation-v1.json").unlink(missing_ok=True)
    except KeyboardInterrupt:
        return
    except (OSError, ObservationFailed):
        parser.exit(1, "Observer cannot publish to the dedicated directory or it is already in use\n")


def stop(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    main()
