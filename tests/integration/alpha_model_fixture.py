"""Extend the pinned owner fixture with Platform profile and routing checks."""

import json
from pathlib import Path
import socket
import subprocess
import sys

import registry_image as owner_fixture


def prepare(work, renderer):
    owner_fixture.prepare(work)
    config = work / "registry"
    off = json.loads((config / "deterministic.json").read_text())
    model = json.loads((config / "model.json").read_text())["model"]
    generation = model["profiles"]["fixture"]["openai"].copy()
    generation["model_id"] = generation.pop("model")
    embedding = {"model_id": "synthetic-embedding", "dimensions": 3, "index_version": "fixture-v1"}
    profiles = {
        "off": dict(off, mode="off", model=None, embedding=None, index=None),
        "on": dict(off, mode="on", embedding=embedding, index=embedding, model={
            "scope": model["scope"], "calls_per_minute": model["calls_per_minute"],
            "generation": generation,
        }),
    }
    for mode, profile in profiles.items():
        source = work / f"{mode}.json"
        source.write_text(json.dumps(profile))
        output = config / f"platform-{mode}.json"
        subprocess.run([sys.executable, "-B", renderer, "--profile", source, "--output", output],
                       check=True)
        output.chmod(0o444)  # Synthetic inputs only; for operator files use the service UID.


def check_boundary():
    f = owner_fixture
    with f.counterpart(f.OWNER, "GET", f.owner) as owner_calls, \
            f.counterpart(f.PROVIDER, "POST", f.provider) as model_calls:
        assert f.goal("Order twenty pieces of SKU NM-1000")["kind"] == "clarification"
        f.goal(f.PARAPHRASE, status=403, tenant=f.identity.OTHER_TENANT)
        f.goal(f.PARAPHRASE, status=403, organization=f.identity.OTHER_ORGANIZATION)
        f.goal(f.PARAPHRASE, status=403, role="platform")
        # A separate write method and an adjacent route are not published by this pilot.
        f.request(f.GOAL, 405, method="PUT")
        f.request(f.GOAL + "/write", 404, method="POST")
        assert owner_calls == model_calls == []
        assert f.goal(f.PARAPHRASE) == f.answer("model")
        assert owner_calls == [("GET", f.ARTICLE)]
        assert model_calls == [("POST", "/v1/chat/completions")]
        health = f.request(f.HEALTH, 200, role="platform")
        assert health == {"fast": "configured", "last_observation": "responded",
                          "configuration_error": None}

    def proposed_write(request):
        response = f.provider(request)
        response["choices"][0]["message"]["content"] = '{"intent":"order","sku":"NM-1000"}'
        return response

    with f.counterpart(f.OWNER, "GET", f.owner) as owner_calls, \
            f.counterpart(f.PROVIDER, "POST", proposed_write) as model_calls:
        f.clarify("model_invalid")
        assert model_calls == [("POST", "/v1/chat/completions")]
        assert owner_calls == []


def check_timeout():
    f = owner_fixture
    # Accept a connection at the TCP boundary but never send a model response.
    # The fixture driver's own 10 s deadline bounds a missing Registry timeout.
    with socket.socket() as stalled:
        stalled.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        stalled.bind(("127.0.0.1", f.PROVIDER))
        stalled.listen(1)
        stalled.settimeout(1)
        f.clarify("model_timed_out")
        connection, _ = stalled.accept()
        connection.close()
    health = f.request(f.HEALTH, 200, role="platform")
    assert health["last_observation"] == "timed_out"
    with f.counterpart(f.OWNER, "GET", f.owner) as owner_calls:
        assert f.goal() == f.answer("deterministic")
        assert owner_calls == [("GET", f.ARTICLE)]


if __name__ == "__main__":
    if sys.argv[1] == "prepare":
        prepare(Path(sys.argv[2]), sys.argv[3])
    elif sys.argv[1] == "boundary":
        check_boundary()
        print("Registry image: read-only boundary and redacted health checks passed")
    elif sys.argv[1] == "timeout":
        check_timeout()
        print("Registry image: model timeout and deterministic fallback checks passed")
    else:
        sys.exit("Unknown alpha model fixture command")
