#!/usr/bin/env python3
"""Render the candidate public synthetic demo edge for review or a local fixture."""

import argparse
import sys

from alpha_domain import edge_config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", default="https://demo.erp4us.cloud")
    parser.add_argument("--identity", default="https://auth.erp4us.cloud")
    parser.add_argument("--demo-route-fixture", action="store_true",
                        help="include the proposed Alpha.3 admin reads on disposable .test origins only")
    args = parser.parse_args()
    try:
        config = edge_config({"workspace": args.workspace, "identity": args.identity},
                             public_synthetic=True, demo_route_fixture=args.demo_route_fixture)
    except ValueError as error:
        parser.error(str(error))
    sys.stdout.buffer.write(config)


if __name__ == "__main__":
    main()
