"""Exercise the real acceptance launcher without authorizing inference."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess

import pytest


PROJECT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = PROJECT / "scripts" / "run_mcp_acceptance_client.sh"


@pytest.mark.parametrize("missing", [
    "TRACE_TESTBED_LIVE_MODEL", "TRACE_TESTBED_EVIDENCE_DIR", "TRACE_TESTBED_LIVE_TIMEOUT_SECONDS",
])
def test_acceptance_launcher_rejects_missing_configuration_on_stderr(
    tmp_path, missing,
):
    environment = {
        name: os.environ[name]
        for name in ("PATH", "HOME", "TMPDIR", "SYSTEMROOT", "LD_LIBRARY_PATH")
        if name in os.environ
    }
    evidence = tmp_path / "evidence"
    runs = tmp_path / "runs"
    environment.update({
        "TRACE_TESTBED_LIVE_MODEL": "bedrock/converse/anthropic.claude-sonnet-4-6",
        "TRACE_TESTBED_EVIDENCE_DIR": str(evidence),
        "TRACE_TESTBED_LIVE_TIMEOUT_SECONDS": "30",
        "RS_MCP_RUNS_ROOT": str(runs),
    })
    del environment[missing]

    result = subprocess.run(
        ["bash", str(SCRIPT_PATH)], cwd=PROJECT, env=environment,
        capture_output=True, text=True, timeout=30, check=False,
    )

    assert result.returncode != 0
    assert result.stdout == "", "Launcher diagnostics must not enter the stdout stream"
    assert missing in result.stderr
    assert not evidence.exists(), "A refused acceptance run wrote evidence"
    assert not runs.exists(), "A refused acceptance run allocated a model job"
