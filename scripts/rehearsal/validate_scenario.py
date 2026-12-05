#!/usr/bin/env python3
"""Validate the rehearsal inventory against its two pinned source checkouts."""

import argparse
import json
from pathlib import Path
import re
import sys


def require_files(root, paths, field):
    if not isinstance(paths, list) or not paths:
        raise ValueError(f"{field} must list source files")
    root = root.resolve()
    for path in paths:
        if not isinstance(path, str) or Path(path).is_absolute() or ".." in Path(path).parts:
            raise ValueError(f"{field} requires checkout-relative paths")
        source = (root / path).resolve()
        if not source.is_relative_to(root) or not source.is_file():
            raise ValueError(f"{field}: missing or out-of-checkout source file: {path}")


def validate(scenario, sources):
    """Return the stage report for the caller to publish after the live run."""
    if type(scenario["schema_version"]) is not int or scenario["schema_version"] != 1:
        raise ValueError("unsupported schema_version; expected 1")
    for name, (root, revision) in sources.items():
        pin = scenario[name]["revision"]
        if not isinstance(pin, str) or not re.fullmatch(r"[a-f0-9]{40}", pin) or pin != revision:
            raise ValueError(f"{name}.revision does not match rehearsal pin {revision}")
        require_files(root, scenario[name]["fixtures"], f"{name}.fixtures")

    backend, _ = sources["backend"]
    if not scenario["seeds"] or not scenario["stages"]:
        raise ValueError("seeds and stages must be nonempty")
    for name, seed in scenario["seeds"].items():
        require_files(backend, [seed["source"]], f"seeds.{name}.source")

    for name, stage in scenario["stages"].items():
        status = stage["status"]
        if status == "exercised":
            require_files(backend, stage["backend_tests"], f"stages.{name}.backend_tests")
        elif status != "unsupported" or "backend_tests" in stage:
            raise ValueError(f"stages.{name} has inconsistent status or test references")
        if not isinstance(stage["scope"], str) or not stage["scope"].strip():
            raise ValueError(f"stages.{name}.scope must describe the rehearsal coverage")

    return "\n".join(
        f"  {name} [{stage['status']}]: {stage['scope']}"
        for name, stage in scenario["stages"].items()
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    for name in ("backend", "ui"):
        parser.add_argument(f"{name}_checkout", type=Path)
        parser.add_argument(f"{name}_revision")
    args = parser.parse_args()
    try:
        report = validate(json.loads(args.inventory.read_text(encoding="utf-8")), {
            "backend": (args.backend_checkout, args.backend_revision),
            "ui": (args.ui_checkout, args.ui_revision),
        })
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
        print(f"{args.inventory}: {error}", file=sys.stderr)
        return 1
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
