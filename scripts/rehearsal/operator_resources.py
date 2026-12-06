"""Read-only resource observations shared by the operator and hosted rehearsal."""

from contextlib import contextmanager
import os
from pathlib import Path
from threading import Event, Thread
import time

from reset_preflight import Refused


def resources(work, docker_root):
    memory = {}
    with Path("/proc/meminfo").open() as meminfo:
        for line in meminfo:
            key, _, value = line.partition(":")
            if key in {"MemTotal", "MemAvailable"}:
                memory[key] = int(value.split()[0]) * 1024
    workspace = os.statvfs(work)
    docker = os.statvfs(docker_root)
    return {
        "total_memory_bytes": memory["MemTotal"],
        "available_memory_bytes": memory["MemAvailable"],
        "available_logical_cpus": len(os.sched_getaffinity(0)),
        "load_average_1m": os.getloadavg()[0],
        "workspace_free_bytes": workspace.f_bavail * workspace.f_frsize,
        "docker_root_free_bytes": docker.f_bavail * docker.f_frsize,
        # Bind mounts can have different mount IDs but refer to the same device.
        "disk_paths_share_device": work.stat().st_dev == docker_root.stat().st_dev,
    }


def cpu_ticks():
    with Path("/proc/stat").open() as stat:
        ticks = [int(value) for value in stat.readline().split()[1:9]]
    return sum(ticks), ticks[3] + ticks[4]  # idle and I/O wait


def busy_percent(before, after):
    total = after[0] - before[0]
    idle = after[1] - before[1]
    if total > 0 and 0 <= idle <= total:
        return round(100 * (total - idle) / total, 1)
    return None


@contextmanager
def measure(work, docker_root):
    before = resources(work, docker_root)
    keys = ("available_memory_bytes", "workspace_free_bytes", "docker_root_free_bytes")
    minimum = {key: before[key] for key in keys}
    first_ticks = previous_ticks = cpu_ticks()
    peak_busy = None
    sample_count = 1
    errors = []
    done = Event()
    evidence = {}

    def observe_headroom(usage):
        nonlocal sample_count
        for key in keys:
            minimum[key] = min(minimum[key], usage[key])
        sample_count += 1

    def sample():
        nonlocal previous_ticks, peak_busy
        try:
            while not done.wait(2):
                observe_headroom(resources(work, docker_root))
                ticks = cpu_ticks()
                busy = busy_percent(previous_ticks, ticks)
                if busy is not None:
                    peak_busy = busy if peak_busy is None else max(peak_busy, busy)
                previous_ticks = ticks
        except (OSError, ValueError, IndexError, KeyError) as error:
            errors.append(error)

    started = time.monotonic()
    sampler = Thread(target=sample)
    sampler.start()
    try:
        yield evidence
    finally:
        done.set()
        sampler.join()
        if errors:
            raise Refused("could not sample host resources") from None
        after = resources(work, docker_root)
        last_ticks = cpu_ticks()
        observe_headroom(after)
        evidence.update(
            elapsed_seconds=round(time.monotonic() - started, 1),
            sample_count=sample_count,
            host_cpu_busy_percent=busy_percent(first_ticks, last_ticks),
            sampled_peak_host_cpu_busy_percent=peak_busy,
            before=before, after=after, sampled_minimum=minimum,
        )
