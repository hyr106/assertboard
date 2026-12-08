"""Compatibility entry point for the original upstream RC handoff experiment."""

from __future__ import annotations

import argparse

from assertboard.cli import main


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--assertions", required=True)
    args = parser.parse_args()
    raise SystemExit(main(["handoff", args.project, "--out", args.output, "--assertions", args.assertions]))
