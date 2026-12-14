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
import stat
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
SOURCE_REVISION = re.compile(r"[a-f0-9]{40}")
COMPONENT_VERSION = re.compile(r"[a-zA-Z0-9.+-]{1,128}")
IMAGE_MANIFEST_TYPES = {
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
}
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
V2_LOG_BYTES = 4 * 1024 * 1024
CODE = re.compile(r"[a-z][a-z0-9_]{0,62}")
CORRELATION = re.compile(rb"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
SEVERITIES = {"debug", "info", "warning", "error"}
REPLICA_FORMAT = ('[{{json .ID}},{{json (.Label "com.docker.compose.project")}},'
                  '{{json (.Label "com.docker.compose.service")}},{{json (.Label "com.docker.compose.oneoff")}},'
                  '{{json (.Label "com.docker.compose.container-number")}}]')
# Do not project environment, process arguments, mount paths or arbitrary labels.
INSPECT_FORMAT = ('{{.State.Status}}\t{{.State.StartedAt}}\t{{.RestartCount}}\t'
                  '{{json .Config.Image}}\t{{.Image}}\t'
                  '{{range .Mounts}}{{if eq .Type "volume"}}v{{end}}{{end}}')
MANIFEST_DESCRIPTOR_FORMAT = ('\t{{with index . "ImageManifestDescriptor"}}'
                              '[{{json (index . "mediaType")}},{{json (index . "digest")}}]'
                              '{{else}}null{{end}}')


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
        identifier, owner, service, oneoff, replica = json.loads(line)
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


def compose_services(project, files, env_file, profiles):
    args = ["compose", "--project-name", project, "--env-file", env_file]
    for file in files:
        args.extend(("--file", file))
    for profile in profiles:
        args.extend(("--profile", profile))
    output = docker([*args, "config", "--no-env-resolution", "--services"], 8192)
    return output.decode("ascii").splitlines()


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
    previous_at = timestamp_ms(sample.get("preread", "0001-01-01T00:00:00Z").encode("ascii"))
    memory = sample.get("memory_stats") or {}
    usage = count(memory.get("usage"))
    stats = memory.get("stats") or {}
    # Docker's Linux working-set convention for cgroup v1 and v2.
    cache = count(stats.get("total_inactive_file", stats.get("inactive_file")))
    working_set = usage - cache if usage is not None and cache is not None and cache <= usage else None
    return (sampled_at, previous_at, cpu_percent(sample),
            measured_count(working_set), measured_count(memory.get("limit")))


def observe_instance(replica, identifier, deadline, writable_size, provenance=None):
    inspected_at = now_ms()
    inspect_format = INSPECT_FORMAT if provenance is None else INSPECT_FORMAT + MANIFEST_DESCRIPTOR_FORMAT
    fields = docker(
        ["container", "inspect", "--format", inspect_format, identifier], 4096,
        deadline=deadline,
    ).decode("ascii").removesuffix("\n").split("\t")
    if len(fields) != (6 if provenance is None else 7):
        raise ObservationFailed
    state, wire_start, restarts, image, image_id, volumes = fields[:6]
    if not re.fullmatch(r"v{0,256}", volumes):
        raise ObservationFailed
    started = timestamp_ms(wire_start.encode("ascii"))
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
            # A restart during stats collection can keep the same ID. Verify
            # the running epoch before joining the counters to this instance.
            confirmed = docker(
                ["container", "inspect", "--format", "{{.State.Status}}\t{{.State.StartedAt}}", identifier],
                128, deadline=deadline,
            ).decode("ascii").removesuffix("\n")
            if started is not None and started <= stamp <= now_ms() and confirmed == f"running\t{wire_start}":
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
    ref_without_digest = ref.partition("@")[0] if ref else ""
    _, tag_separator, tag = ref_without_digest.rsplit("/", 1)[-1].partition(":")
    instance = {
        "replica": replica, "state": state, "observed_at_unix_ms": inspected_at,
        "started_at_unix_ms": started,
        "uptime_ms": (inspected_at - started) if state == "running" and started is not None else None,
        "restart_count": measured_count(int(restarts)),
        "configured_image": ref, "configured_image_tag": tag if tag_separator else None,
        "image_config_digest": image_id if DIGEST.fullmatch(image_id) else None,
        "metrics_at_unix_ms": sampled_at, "cpu_percent": cpu, "memory_bytes": memory,
        "memory_limit_bytes": limit, "writable_layer_bytes": size,
        "volume_mount_count": len(volumes), "volume_used_bytes": measure("unsupported"),
    }
    if provenance is not None:
        descriptor = json.loads(fields[6])
        project_build(instance, descriptor, provenance, deadline)
    return instance


def project_build(instance, descriptor, recorded, deadline):
    observed_manifest = None
    if isinstance(descriptor, list) and len(descriptor) == 2:
        media_type, digest = descriptor
        if (isinstance(media_type, str) and media_type in IMAGE_MANIFEST_TYPES
                and isinstance(digest, str) and DIGEST.fullmatch(digest)):
            observed_manifest = digest
    build = recorded.get("build")
    config = instance["image_config_digest"]
    if build and config == build["config_digest"]:
        # Older stores omit the descriptor. Confirm the daemon associates this
        # config with the signed single-manifest pin. An index pin or a tag
        # cannot establish which manifest the container selected.
        if descriptor is None and (ref := instance["configured_image"]):
            pin = ref.partition("@")[2]
            if pin == build["manifest_digest"] == recorded["image"].partition("@")[2]:
                try:
                    references = json.loads(docker(
                        ["image", "inspect", "--format", "{{json .RepoDigests}}", config],
                        4096, deadline=deadline,
                    ))
                    if any(isinstance(item, str) and item.partition("@")[2] == pin
                           for item in (references or [])):
                        observed_manifest = pin
                except (ObservationFailed, OSError, ValueError, TypeError):
                    pass
        if observed_manifest == build["manifest_digest"]:
            instance["component_build"] = {
                "state": "verified", "version": recorded["version"],
                "source_revision": build["source_revision"], "built_at": build["built_at"],
            }
    instance.setdefault("component_build", {"state": "unknown"})
    instance["image_manifest_digest"] = observed_manifest


def observe_service(replicas, deadline, writable_size, provenance):
    if replicas is None:
        return {"state": "unavailable", "instances": []}
    instances = []
    for replica, identifier in sorted(replicas.items()):
        try:
            instances.append(observe_instance(replica, identifier, deadline, writable_size, provenance))
        except (ObservationFailed, OSError, ValueError):
            instances.append({"replica": replica, "state": "unavailable"})
    return {"state": "present" if replicas else "absent", "instances": instances}


def runtime_inventory(project, services, writable_size, provenance=None):
    now = now_ms()
    deadline = time.monotonic() + 12
    report = {"version": 2 if provenance is None else 3, "project": project, "state": "unavailable",
              "observed_at_unix_ms": None, "expires_at_unix_ms": None, "services": None}
    try:
        sources = configured_inventory(project, services, deadline)
    except (ObservationFailed, OSError, ValueError, TypeError, AttributeError):
        return report, None
    with ThreadPoolExecutor(max_workers=8) as pool:
        samples = {service: pool.submit(observe_service, replicas, deadline, writable_size,
                                        None if provenance is None else provenance.get(service, {}))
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
    if event is None:
        return None
    try:
        ms = timestamp_ms(stamp)
    except ValueError:
        return None
    if not since <= ms < until:
        return None
    severity, code = event
    return {"observed_at_unix_ms": ms, "service": service, "severity": severity, "code": code}


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate event catalog field")
    return fields


def event_catalog(path, services):
    if path is None:
        return {}
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as file:
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            raise ValueError("Use a regular event catalog file")
        raw = file.read(65537)
    if len(raw) > 65536:
        raise ValueError("Event catalog exceeds 64 KiB")
    model = json.loads(raw, object_pairs_hook=unique_fields)
    if (not isinstance(model, dict) or set(model) != {"version", "services"}
            or type(model["version"]) is not int or model["version"] != 1
            or not isinstance(model["services"], dict) or not model["services"].keys() <= set(services)):
        raise ValueError("Event catalog must match the configured services")
    for events in model["services"].values():
        if not isinstance(events, dict) or not 1 <= len(events) <= 64:
            raise ValueError("Select 1–64 allowed codes per service")
        for code, policy in events.items():
            if (not CODE.fullmatch(code) or not isinstance(policy, dict)
                    or set(policy) != {"severity", "correlation"}
                    or not isinstance(policy["severity"], str) or policy["severity"] not in SEVERITIES
                    or type(policy["correlation"]) is not bool):
                raise ValueError("Event codes require an allowed severity and an explicit correlation policy")
    return model["services"]


def structured_event(service, replica, line, since, until, allowed):
    if len(line) > 160:
        return None
    stamp, _, message = line.partition(b" ")
    if service in DIAGNOSTICS:
        legacy = diagnostic(service, line, since, until)
        if legacy:
            return dict(legacy, replica=replica, correlation_id=None)
    prefix, _, metadata = message.partition(b" ")
    if prefix != b"erp4us-diagnostic-v2":
        return None
    code, separator, correlation = metadata.partition(b" ")
    if not code.isascii() or not (policy := allowed.get(code.decode("ascii"))):
        return None
    if separator and (not policy["correlation"] or not CORRELATION.fullmatch(correlation)):
        return None
    try:
        ms = timestamp_ms(stamp)
    except ValueError:
        return None
    if not since <= ms < until:
        return None
    return {"observed_at_unix_ms": ms, "service": service, "replica": replica,
            "severity": policy["severity"], "code": code.decode("ascii"),
            "correlation_id": correlation.decode("ascii") if separator else None}


def log_lines(identifier, since, until, deadline=None):
    output = docker(["logs", "--timestamps", "--since", wire_time(max(0, since - 1)),
                     "--until", wire_time(until), identifier],
                    2 * 1024 * 1024, logs=True, deadline=deadline)
    return output.removesuffix(b"\n").split(b"\n", MAX_LOG_LINES) if output else []


def new_records(containers, since, until):
    records = []
    for service in DIAGNOSTICS.keys() & containers.keys():
        lines = log_lines(containers[service], since, until)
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
    def __init__(self, budget=None):
        self.generation = uuid4().hex
        self.first = 0
        self.records = deque()
        self.record_bytes = 0
        self.budget = ARTIFACT_BYTES - 1024 if budget is None else budget

    def add(self, records, now):
        for record in records:
            encoded = encode(record)
            self.records.append((record["observed_at_unix_ms"], encoded))
            self.record_bytes += len(encoded) + 1
        # Reserve enough room for the fixed artifact metadata, along with separators.
        while self.records and (self.records[0][0] <= now - DAY_MS
                                or self.record_bytes > self.budget):
            _, expired = self.records.popleft()
            self.record_bytes -= len(expired) + 1
            self.first += 1

    def encode(self):
        # The beginning of any retained generation is an explicit history boundary.
        metadata = encode({"generation": self.generation, "first": self.first})
        records = b",".join(encoded for _, encoded in self.records)
        return metadata[:-1] + b',"records":[' + records + b"]}"


class ServiceEvents:
    def __init__(self, budget):
        self.budget = budget
        self.sources = None
        self.through = None
        self.gap = "observer_started"
        self.window = None

    def read(self, service, replicas, until, allowed, deadline):
        if replicas is None:
            return self.unavailable("inventory_unavailable")
        state = "available" if replicas else "absent"
        changed = self.sources is not None and replicas != self.sources
        if self.through is None or changed or not 0 < until - self.through < FRESH_MS:
            if changed:
                self.gap = "source_changed"
            elif self.through is not None:
                self.gap = "poll_gap"
            self.window = Window(self.budget)
            self.since = until
            self.through = until
            if replicas:
                # There is no confirmed read yet in this generation.
                state = "pending"
        records = []
        line_count = 0
        if self.through < until:
            try:
                for replica, identifier in sorted(replicas.items()):
                    lines = log_lines(identifier, self.through, until, deadline)
                    line_count += len(lines)
                    if line_count > MAX_LOG_LINES:
                        raise ObservationFailed
                    records.extend(record for line in lines if (record := structured_event(
                        service, replica, line, self.through, until, allowed,
                    )))
            except (ObservationFailed, OSError, ValueError):
                return self.unavailable("read_failed")
        self.window.add(sorted(records, key=lambda record: record["observed_at_unix_ms"]), until)
        self.through = until
        self.sources = replicas
        return {"state": state, "gap": self.gap,
                "started_at_unix_ms": self.since, "through_unix_ms": until,
                "window": json.loads(self.window.encode())}

    def unavailable(self, reason):
        self.gap = reason
        self.window = self.through = None
        return {"state": "unavailable", "gap": reason, "started_at_unix_ms": None,
                "through_unix_ms": None, "window": None}


class EventFeeds:
    def __init__(self, services, catalog):
        self.catalog = catalog
        enabled = (DIAGNOSTICS.keys() | catalog.keys()) & set(services)
        self.feeds = {service: ServiceEvents(V2_LOG_BYTES // len(enabled)) for service in enabled}
        self.unsupported = sorted(set(services) - enabled)

    def poll(self, sources, now):
        deadline = time.monotonic() + 8
        with ThreadPoolExecutor(max_workers=8) as pool:
            samples = {service: pool.submit(feed.read, service, sources.get(service), now,
                                            self.catalog.get(service, {}), deadline)
                       for service, feed in sorted(self.feeds.items())}
            result = {service: sample.result() for service, sample in samples.items()}
        result.update({service: {"state": "unsupported", "gap": None, "started_at_unix_ms": None,
                                 "through_unix_ms": None, "window": None}
                       for service in self.unsupported})
        return result


def publish(directory, project, now, services, window):
    metadata = encode({"version": 1, "project": project,
                       "observed_at_unix_ms": now, "services": services})
    payload = metadata[:-1] + b',"logs":' + (window.encode() if window else b"null") + b"}"
    publish_artifact(directory, "observation-v1.json", "observation.next", payload)


def publish_artifact(directory, filename, temporary_name, payload):
    if len(payload) > ARTIFACT_BYTES:
        raise ObservationFailed
    pending = directory / temporary_name
    pending.unlink(missing_ok=True)
    with pending.open("xb") as file:
        file.write(payload)
        file.flush()
        os.fchmod(file.fileno(), 0o444)
    pending.replace(directory / filename)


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


def configured_sample(args, services, feeds):
    # Keep a log watermark at the start of the poll so the next interval can
    # collect lines emitted while this poll was inspecting other containers.
    now = now_ms()
    versions = None
    provenance = None
    if args.component_provenance:
        versions = release_versions(args, provenance=True)
        provenance = versions.get("installed", {}).get("components") or {}
    report, sources = runtime_inventory(args.project, services, args.writable_layer_size, provenance)
    report["logs"] = feeds.poll(sources or {}, now)
    report["versions"] = versions if versions is not None else release_versions(args)
    return report


def component_identities(components):
    if components is None:
        return None
    if not isinstance(components, dict) or set(components) != {"master-data", "mongo"}:
        raise ValueError("Invalid recorded components")
    result = {}
    for service, component in components.items():
        version, image = component["version"], component["image"]
        if (not COMPONENT_VERSION.fullmatch(version) or len(image) > 255 or
                not IMAGE_REF.fullmatch(image) or not DIGEST.fullmatch(image.partition("@")[2])):
            raise ValueError("Invalid component identity")
        build = component["build"]
        if build is not None:
            manifest, config = build["manifest_digest"], build["config_digest"]
            revision, built_at = build["source_revision"], build["built_at"]
            if (not DIGEST.fullmatch(manifest) or not DIGEST.fullmatch(config) or
                    not SOURCE_REVISION.fullmatch(revision)):
                raise ValueError("Invalid component build")
            if built_at is not None:
                # The CLI validated RFC 3339; project only a bounded UTC timestamp.
                if built_at.endswith("+00:00"):
                    built_at = built_at.removesuffix("+00:00") + "Z"
                if not STAMP.fullmatch(built_at.encode("ascii")):
                    raise ValueError("Invalid component build timestamp")
            build = {"manifest_digest": manifest, "config_digest": config,
                     "source_revision": revision, "built_at": built_at}
        result[service] = {"version": version, "image": image, "build": build}
    return result


def release_identity(record, provenance):
    version = record["platform_version"]
    digest = record["manifest_sha256"]
    if (not re.fullmatch(r"[a-zA-Z0-9.-]{1,128}", version)
            or not CONTAINER_ID.fullmatch(digest)):
        raise ValueError("Invalid release identity")
    identity = {"platform_version": version, "manifest_sha256": digest}
    if provenance:
        identity["components"] = component_identities(record.get("components"))
    return identity


def release_versions(args, provenance=False):
    if args.erpctl_root is None:
        return {"state": "not_configured"}
    command = [args.erpctl, "--root", args.erpctl_root, "--output", "json",
               "runtime-versions", "--project", args.project]
    if args.candidate:
        manifest, signature, policy, trust_pin = args.candidate
        command.extend(["candidate", "--manifest", manifest, "--signature", signature,
                        "--trust-policy", policy, "--trust-sha256", trust_pin])
    try:
        report = json.loads(bounded_command(command, 4096))
        if report["project"] != args.project:
            raise ObservationFailed
        installed = release_identity(report["installed"], provenance)
        supplied = report["candidate"]
        if supplied["state"] == "verified" and supplied["relation"] in {
            "older", "newer", "same", "version_conflict",
        }:
            candidate = dict(release_identity(supplied, provenance), state="verified", relation=supplied["relation"])
            if provenance:
                compatible = (supplied["relation"] in {"newer", "same"} and
                              supplied.get("compatibility") == "compatible")
                candidate["compatibility"] = "compatible" if compatible else "unknown"
        elif supplied["state"] in {"not_configured", "unavailable"}:
            candidate = {"state": supplied["state"]}
        else:
            raise ObservationFailed
    except (ObservationFailed, OSError, ValueError, TypeError, KeyError, AttributeError):
        return {"state": "unavailable"}
    return {"state": "available", "observed_at_unix_ms": now_ms(), "installed": installed,
            "candidate": candidate}


def observe_configured(args, services, feeds, filename, temporary_name):
    while True:
        report = configured_sample(args, services, feeds)
        publish_artifact(args.directory, filename, temporary_name, encode(report))
        time.sleep(POLL_SECONDS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--service", action="append", default=[],
                        help="include an operator-configured service in v2 (repeatable)")
    parser.add_argument("--compose-file", action="append", default=[],
                        help="read enabled v2 service names from these operator-reviewed files (repeatable)")
    parser.add_argument("--compose-env-file", default="/dev/null")
    parser.add_argument("--compose-profile", action="append", default=[])
    parser.add_argument("--event-catalog", type=Path, help="reviewed v2 event code policy")
    parser.add_argument("--erpctl", default="erpctl", help="trusted local erpctl binary")
    parser.add_argument("--erpctl-root", type=Path, help="registered development deployment for version metadata")
    parser.add_argument("--candidate", nargs=4, metavar=("MANIFEST", "SIGNATURE", "POLICY", "TRUST_SHA256"),
                        help="read-only candidate verification for --erpctl-root")
    parser.add_argument("--writable-layer-size", action="store_true",
                         help="opt in to Docker writable-layer size queries for v2")
    parser.add_argument("--component-provenance", action="store_true",
                         help="select the v3 artifact with verified component build identity")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--directory", type=Path)
    mode.add_argument("--snapshot", action="store_true", help="print one redacted observation")
    args = parser.parse_args()
    if not PROJECT.fullmatch(args.project) or args.project in {"erp4us", "erp4us-preview"}:
        parser.error("Select a named disposable Compose project")
    if args.compose_file and args.service:
        parser.error("Use --compose-file or --service, not both")
    if not args.compose_file and (args.compose_profile or args.compose_env_file != "/dev/null"):
        parser.error("Compose options require --compose-file")
    try:
        services = args.service
        if args.compose_file:
            services = compose_services(args.project, args.compose_file, args.compose_env_file, args.compose_profile)
        if (len(services) > MAX_SERVICES or len(set(services)) != len(services)
                or any(not SERVICE.fullmatch(service) for service in services)
                or (args.compose_file and not services)):
            raise ValueError("Select 1–64 distinct configured service names")
        if (args.writable_layer_size or args.event_catalog or args.erpctl_root
                or args.component_provenance) and not services:
            raise ValueError("Configured observation options require --compose-file or --service")
        if args.candidate and not args.erpctl_root:
            raise ValueError("--candidate requires --erpctl-root")
        feeds = EventFeeds(services, event_catalog(args.event_catalog, services))
    except (ObservationFailed, OSError, ValueError):
        parser.exit(1, "Observer cannot load a bounded Compose service list or event catalog\n")
    services = sorted(services)
    if args.snapshot:
        try:
            report = configured_sample(args, services, feeds) if services else snapshot(args.project)
            print(encode(report).decode("ascii"))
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
            filename = "observation-v2.json" if services else "observation-v1.json"
            temporary_name = "observation-v2.next" if services else "observation.next"
            if args.component_provenance:
                filename, temporary_name = "observation-v3.json", "observation-v3.next"
            try:
                if services:
                    observe_configured(args, services, feeds, filename, temporary_name)
                else:
                    observe(directory, args.project)
            finally:
                (directory / temporary_name).unlink(missing_ok=True)
                (directory / filename).unlink(missing_ok=True)
    except KeyboardInterrupt:
        return
    except (OSError, ObservationFailed):
        parser.exit(1, "Observer cannot publish to the dedicated directory or it is already in use\n")


def stop(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    main()
