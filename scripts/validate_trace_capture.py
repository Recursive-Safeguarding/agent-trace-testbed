#!/usr/bin/env python3
"""Validate a retained trace capture offline, without any model request."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_adapter.capture_validation import validate_capture


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="Directory containing trajectory.json and harbor/")
    args = parser.parse_args()
    try:
        report = validate_capture(args.capture)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Capture validation failed: {exc}\n")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
