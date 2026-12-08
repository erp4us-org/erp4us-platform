#!/usr/bin/env python3
"""Render the candidate public synthetic demo edge for review or a local fixture."""

import argparse
import sys

from alpha_domain import edge_config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", default="https://demo.erp4us.cloud")
    parser.add_argument("--identity", default="https://auth.erp4us.cloud")
    args = parser.parse_args()
    try:
        config = edge_config({"workspace": args.workspace, "identity": args.identity},
                             public_synthetic=True)
    except ValueError as error:
        parser.error(str(error))
    sys.stdout.buffer.write(config)


if __name__ == "__main__":
    main()
