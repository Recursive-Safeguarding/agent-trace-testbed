"""Import the retained reference interpreter of agent-trace-contracts, after a check that no file of it was changed."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys


INTERPRETER = Path(__file__).resolve().parents[1] / "evidence/trace-testbed-2026-10-29/replay/reference-interpreter"


def load(interpreter: Path) -> tuple[Path, bytes]:
    """Put the interpreter on the import path. Return the file of its monitor and its source manifest."""
    def require(condition: bool, message: str) -> None:
        if not condition:
            raise ValueError(message)

    source_bytes = (interpreter / "SOURCE.json").read_bytes()
    require(source_bytes == (INTERPRETER / "SOURCE.json").read_bytes(),
            "reference SOURCE.json differs from the retained canonical manifest")
    expected_sources = json.loads(source_bytes)["unchanged_source_files"]
    for relative, expected_sha256 in expected_sources.items():
        candidate = interpreter / relative
        require(candidate.is_file(), f"missing reference file {relative}")
        actual = hashlib.sha256(candidate.read_bytes()).hexdigest()
        require(actual == expected_sha256, f"reference file {relative} differs from its recorded identity")
    extra = sorted(
        path.relative_to(interpreter).as_posix()
        for path in (interpreter / "src").rglob("*.py")
        if path.relative_to(interpreter).as_posix() not in expected_sources
    )
    require(not extra, f"reference interpreter has unrecorded Python files: {extra}")
    sys.path.insert(0, str(interpreter / "src"))

    import rs_metalang_ref.monitor as reference_monitor

    monitor_path = Path(reference_monitor.__file__).resolve()
    require(monitor_path.is_relative_to(interpreter), "A different interpreter was imported")
    return monitor_path, source_bytes
