"""Verify the single-platform export and collect its embedded inventory without loading it."""

import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
import tarfile


def verified_blob(layout, descriptor):
    digest = descriptor["digest"]
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError(f"Invalid OCI digest: {digest}")
    blob = layout / "blobs" / "sha256" / digest.removeprefix("sha256:")
    with blob.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != f"sha256:{actual}" or descriptor["size"] != blob.stat().st_size:
        raise ValueError(f"OCI blob does not match its descriptor: {digest}")
    return blob


def collect_inventory(layers, evidence):
    inventory = evidence / "inventory"
    inventory.mkdir()
    prefix = PurePosixPath("usr/share/mongo-candidate")
    for layer in layers:
        with tarfile.open(layer, "r|*") as archive:
            for entry in archive:
                path = PurePosixPath(entry.name)
                if path.parent != prefix:
                    continue
                if not entry.isfile() or path.name.startswith(".wh."):
                    raise ValueError(f"Unexpected OCI inventory entry: {path}")
                with (inventory / path.name).open("xb") as output:
                    output.write(archive.extractfile(entry).read())
    for name in ("base-rpms.txt", "payload.sha256", "publisher.sha256", "signatures.txt"):
        if not (inventory / name).stat().st_size:
            raise ValueError(f"Empty OCI inventory file: {name}")
    for line in (inventory / "publisher.sha256").read_text().splitlines():
        name = line.split()[1]
        if name.endswith(".rpm") and not (inventory / f"{name}.files").stat().st_size:
            raise ValueError(f"Empty RPM inventory: {name}")


def verify(evidence):
    layout = evidence / "oci"
    index = (layout / "index.json").read_bytes()
    (descriptor,) = json.loads(index)["manifests"]
    if descriptor["mediaType"] != "application/vnd.oci.image.manifest.v1+json":
        raise ValueError("Expected one OCI image manifest")
    manifest = verified_blob(layout, descriptor).read_bytes()
    image_manifest = json.loads(manifest)
    config_descriptor = image_manifest["config"]
    config = verified_blob(layout, config_descriptor).read_bytes()
    metadata = json.loads((evidence / "build.json").read_bytes())
    if (descriptor["digest"] != metadata["containerimage.digest"]
            or config_descriptor["digest"] != metadata["containerimage.config.digest"]):
        raise ValueError("OCI manifest/config do not match BuildKit metadata")
    image = json.loads(config)
    if (image["os"], image["architecture"], image["config"]["User"]) != ("linux", "amd64", "1000:1000"):
        raise ValueError("Unexpected OCI platform or runtime user")
    layers = [verified_blob(layout, layer) for layer in image_manifest["layers"]]
    collect_inventory(layers, evidence)
    (evidence / "index.json").write_bytes(index)
    (evidence / "manifest.json").write_bytes(manifest)
    (evidence / "config.json").write_bytes(config)


if __name__ == "__main__":
    try:
        verify(Path(sys.argv[1]))
    except (OSError, KeyError, ValueError, tarfile.TarError) as error:
        sys.exit(f"OCI evidence verification failed: {error}")
