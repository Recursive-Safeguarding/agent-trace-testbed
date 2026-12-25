"""The host environment has one dependency authority: the root ``uv.lock``.

``runtimes/trace_testbed/requirements.txt`` is text derived from that lock for the host
extras the testbed runs with (``mcp`` and ``dev``). Each run's source identity
records its hash. For each package name, the version and hashes of its last
``name==version`` line must be those that ``uv export`` writes from the lock.
Comments, environment markers, the order of the packages and all other lines
are not compared.
"""

from __future__ import annotations

import re
from pathlib import Path
import shutil
import subprocess

from packaging.utils import canonicalize_name

import pytest

PROJECT = Path(__file__).resolve().parents[1]
DERIVED = Path("runtimes/trace_testbed/requirements.txt")
# The regeneration command, run from the checkout root.
EXPORT_COMMAND = [
    "uv", "export", "--locked", "--extra", "mcp", "--extra", "dev",
    "--no-emit-project", "--output-file", str(DERIVED),
]


def locked_pins(path: Path) -> dict[str, dict[str, object]]:
    packages = {}
    current = None
    for line in path.read_text().splitlines():
        match = re.match(r"^([A-Za-z0-9_.-]+)==([^\s]+)", line.strip())
        if match:
            current = canonicalize_name(match.group(1))
            packages[current] = {"version": match.group(2), "hashes": []}
        elif line.strip().startswith("--hash=sha256:") and current is not None:
            packages[current]["hashes"].append(line.strip())
    return packages


def test_the_host_requirements_are_the_locked_export(tmp_path):
    shutil.copyfile(PROJECT / "pyproject.toml", tmp_path / "pyproject.toml")
    shutil.copyfile(PROJECT / "uv.lock", tmp_path / "uv.lock")
    (tmp_path / DERIVED).parent.mkdir(parents=True)

    exported = subprocess.run(EXPORT_COMMAND, cwd=tmp_path, capture_output=True, text=True)

    assert exported.returncode == 0, exported.stderr
    expected = locked_pins(tmp_path / DERIVED)
    committed = locked_pins(PROJECT / DERIVED)
    assert committed == expected, (
        f"{DERIVED} does not have the locked package names, versions and hashes. "
        f"Regenerate it with: {' '.join(EXPORT_COMMAND)}"
    )
