"""The Claude Code cancellation driver accepts the empty evidence folder that the row runner makes, and still refuses stale evidence.

scripts/run_capture_row.py creates `<stage>/row/evidence` before it
starts pytest and passes it as TRACE_TESTBED_EVIDENCE_DIR; the Mini cancellation driver accepts that folder while it is empty
(tests/test_live_interruption.py, "Use a fresh evidence directory"), and the Claude Code driver accepts it too. Each case
runs the driver's own registered node in a subprocess, with the runner's folders and a runs
folder that already holds a file, so that the driver stops at its next precondition, before it starts a server or calls a model.
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

import pytest

PROJECT = Path(__file__).resolve().parents[1]
NODE = "tests/test_live_interruption.py::test_claude_code_cancellation_retains_an_executed_mcp_action"


def run_driver(tmp_path, *, stale: bool):
    evidence, runs = tmp_path / "row" / "evidence", tmp_path / "row" / "runs"
    evidence.mkdir(parents=True)
    runs.mkdir()
    (runs / "earlier-run").write_text("a run folder that is not empty\n")
    if stale:
        (evidence / "verdict.json").write_text("{}\n")
    environment = {**os.environ,
                   "TRACE_TESTBED_CLAUDE_INTERRUPT_CONTROL": "1",
                   "TRACE_TESTBED_MCP_AGENT_MODEL": "bedrock/us.anthropic.claude-sonnet-4-6",
                   "TRACE_TESTBED_EVIDENCE_DIR": str(evidence), "RS_MCP_RUNS_ROOT": str(runs),
                   "TRACE_TESTBED_LIVE_TIMEOUT_SECONDS": "1", "TRACE_TESTBED_INTERRUPT_FINALIZE_TIMEOUT_SECONDS": "1",
                   "RS_MCP_TASKS_PARENT": str(PROJECT / "runtimes" / "trace_testbed" / "task"), "RS_MCP_COST_LIMIT_USD": "0.01",
                   "AWS_BEARER_TOKEN_BEDROCK": "not-a-token", "AWS_REGION": "us-east-1", "AWS_DEFAULT_REGION": "us-east-1"}
    completed = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-o", "addopts=", "-q", NODE],
                               cwd=PROJECT, env=environment, capture_output=True, text=True, timeout=300)
    return completed.returncode, completed.stdout + completed.stderr


@pytest.mark.parametrize("stale,refusal", [(False, "Use an isolated empty runs directory"), (True, "Use a fresh evidence directory")])
def test_the_claude_code_cancellation_driver_takes_the_runners_evidence_folder(tmp_path, stale, refusal):
    status, output = run_driver(tmp_path, stale=stale)
    assert status == 1, output[-2000:]
    assert "FileExistsError" not in output, output[-2000:]
    assert refusal in output, output[-2000:]
