"""A launched mini-swe-agent stops at its cost limit.

The agent prices each reply through LiteLLM and adds the price to the cost of its run. Harbor starts it with
`cost_tracking: ignore_errors`, so a reply that cannot be priced counts as 0: the record then holds no cost, and
the limit that the server reads from `RS_MCP_COST_LIMIT_USD` stops no run.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from mcp_adapter.locked_agent import DURABLE_AGENT_CLASS

REPO = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("model", [
    "bedrock/converse/global.openai.gpt-6.1-terra",
    "bedrock/converse/qwen.qwen3-coder-next",
])
def test_a_launched_agent_stops_at_its_cost_limit(tmp_path, model):
    """The first reply costs more than the limit, so the agent asks for no second one."""
    record = tmp_path / "mini-swe-agent.trajectory.json"
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({
        "task": "Run the command.", "first_command": "true", "cwd": str(tmp_path), "output_path": str(record),
        "agent_class": DURABLE_AGENT_CLASS, "litellm_model": model, "cost_limit": 1e-9, "step_limit": 3,
    }))
    # A process of its own, as in the container: what other tests import cannot help the agent here.
    run = subprocess.run(
        [sys.executable, str(REPO / "tests" / "durable_agent_runner.py"), str(spec)], cwd=REPO,
        env={**os.environ, "PYTHONPATH": str(REPO), "LITELLM_LOCAL_MODEL_COST_MAP": "True"},
        capture_output=True, text=True, timeout=120,
    )
    assert run.returncode == 0, run.stderr[-2000:]
    info = json.loads(record.read_text())["info"]
    assert info["model_stats"]["instance_cost"] > 0
    assert info["model_stats"]["api_calls"] == 1
    assert info["exit_status"] == "LimitsExceeded"
