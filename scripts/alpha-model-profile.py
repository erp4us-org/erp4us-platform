#!/usr/bin/env python3
"""Render Registry workspace pilot configuration for disposable rehearsals."""

import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from uuid import UUID


def require(condition, field):
    if not condition:
        raise ValueError(field)


def fields(value, expected, field):
    require(isinstance(value, dict) and value.keys() == set(expected.split()), field)
    return value


def loopback(value, field):
    # This profile publishes neither model nor owner sockets. Use IPv4 as in
    # the Registry runtime proof and reject URLs, names and wildcard listeners.
    require(isinstance(value, str), field)
    match = re.fullmatch(r"(127(?:\.[0-9]{1,3}){3}):([1-9][0-9]{0,4})", value)
    require(match is not None, field)
    require(int(match[2]) <= 65535, field)
    try:
        ipaddress.IPv4Address(match[1])
    except ValueError:
        raise ValueError(field) from None
    return value


def identifier(value, field):
    require(isinstance(value, str) and 0 < len(value) <= 128
            and value.isascii() and all(32 < ord(char) < 127 for char in value), field)


def integer(value, maximum, field):
    require(type(value) is int and 1 <= value <= maximum, field)


def mount_path(value, field):
    require(isinstance(value, str) and re.fullmatch(r"/[A-Za-z0-9_./-]+", value)
            and all(part not in ("", ".", "..") for part in value[1:].split("/")), field)


def fixture_https(value, owners):
    field = "model.generation.endpoint"
    endpoint = fields(value, "origin connect_ip ca_file", field)
    origin = endpoint["origin"]
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    match = re.fullmatch(rf"https://((?:{label}\.)+invalid)(?::([1-9][0-9]{{0,4}}))?",
                         origin) if isinstance(origin, str) else None
    require(match is not None and len(match[1]) <= 253, f"{field}.origin")
    port = int(match[2] or 443)
    ip = endpoint["connect_ip"]
    require(isinstance(ip, str), f"{field}.connect_ip")
    socket = loopback(f"{ip}:{port}", f"{field}.connect_ip or port")
    require(socket not in owners, f"{field} overlaps owner")
    mount_path(endpoint["ca_file"], f"{field}.ca_file")
    return endpoint


def embedding_identity(value, field):
    fields(value, "model_id dimensions index_version", field)
    identifier(value["model_id"], f"{field}.model_id")
    identifier(value["index_version"], f"{field}.index_version")
    integer(value["dimensions"], 2**32 - 1, f"{field}.dimensions")
    return value


def render(profile):
    fields(profile, "mode master_data inventory model embedding index", "profile fields")
    config = {owner: loopback(profile[owner], owner) for owner in ("master_data", "inventory")}
    if profile["mode"] == "off":
        require(all(profile[key] is None for key in ("model", "embedding", "index")), "off profile")
        return config
    require(profile["mode"] in ("on", "trusted-https"), "mode")
    https = profile["mode"] == "trusted-https"
    model = fields(profile["model"], "scope calls_per_minute generation", "model fields")
    scope = fields(model["scope"], "tenant organization", "model.scope")
    for key, value in scope.items():
        field = f"model.scope.{key}"
        require(isinstance(value, str), field)
        try:
            parsed = UUID(value)
        except ValueError:
            raise ValueError(field) from None
        require(parsed.int != 0 and str(parsed) == value, field)
    integer(model["calls_per_minute"], 60, "model.calls_per_minute")
    generation = fields(model["generation"], "endpoint model_id max_input_tokens secret_file",
                        "model.generation")
    if https:
        endpoint = fixture_https(generation["endpoint"], config.values())
        require(profile["embedding"] is None and profile["index"] is None,
                "trusted-https fixture does not admit an embedding/index configuration")
    else:
        endpoint = loopback(generation["endpoint"], "model.generation.endpoint")
        require(endpoint not in config.values(), "model.generation.endpoint overlaps owner")
    identifier(generation["model_id"], "model.generation.model_id")
    integer(generation["max_input_tokens"], 2048, "model.generation.max_input_tokens")
    secret_file = generation["secret_file"]
    if https or secret_file is not None:
        mount_path(secret_file, "model.generation.secret_file")
    if https:
        require(secret_file != endpoint["ca_file"], "model.generation.secret_file overlaps CA")

    # Only the text route exists in the published image. Keep the embedding
    # contract out of Registry until there is an owner adapter and index.
    if profile["embedding"] is not None or profile["index"] is not None:
        embedding = embedding_identity(profile["embedding"], "embedding")
        index = embedding_identity(profile["index"], "index")
        require(embedding == index, "embedding/index mismatch; reindex required")
    openai = {"endpoint": endpoint, "model": generation["model_id"],
              "max_input_tokens": generation["max_input_tokens"]}
    if secret_file is not None:
        openai["secret_file"] = secret_file
    model_config = {
        "scope": scope, "egress": "trusted_https" if https else "loopback_no_upstream",
        "calls_per_minute": model["calls_per_minute"],
        "routes": {"fast": "generation"},
        "profiles": {"generation": {"capability": "text", "openai": openai}},
    }
    if https:
        model_config["routes"].update(assistant="assistant", reasoning="reasoning", embedding="embedding")
        model_config["profiles"].update(
            assistant={"capability": "text"}, reasoning={"capability": "text"},
            embedding={"capability": "embedding"},
        )
    config["model"] = model_config
    return config


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON field")
        result[key] = value
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        with args.profile.open("rb") as source:
            raw = source.read(16385)
        require(len(raw) <= 16384, "profile size")
        try:
            profile = json.loads(raw, object_pairs_hook=unique_fields)
        except (json.JSONDecodeError, UnicodeError, RecursionError):
            raise ValueError("invalid profile JSON") from None
        data = json.dumps(render(profile), indent=2) + "\n"
        # Stage privately next to the destination and atomically publish a
        # complete file, preserving any existing output.
        with tempfile.NamedTemporaryFile(mode="w", dir=args.output.parent) as output:
            output.write(data)
            output.flush()
            os.link(output.name, args.output)
    except ValueError as error:
        print(f"alpha model profile: {error}", file=sys.stderr)
        return 1
    except OSError:
        print("alpha model profile: cannot read input or write new output", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
