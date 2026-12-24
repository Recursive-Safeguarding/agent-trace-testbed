"""The runtime that uv.lock locks, which some tests run, and the README command that creates it."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[1]
LOCKED_PYTHON = PROJECT / ".venv" / "bin" / "python"
# README.md, "Setup": run from the checkout root.
SETUP_COMMANDS = "uv sync --locked --extra mcp --extra dev --python 3.12"


def require_locked_runtime() -> Path:
    """The locked runtime's interpreter; without it the test fails, naming the setup commands."""
    if not (LOCKED_PYTHON.is_file() and os.access(LOCKED_PYTHON, os.X_OK)):
        pytest.fail(
            f"{LOCKED_PYTHON.relative_to(PROJECT)} is missing. This test runs the "
            "locked runtime; create it from the checkout root with the README "
            f"setup command:\n  {SETUP_COMMANDS}",
            pytrace=False,
        )
    return LOCKED_PYTHON
