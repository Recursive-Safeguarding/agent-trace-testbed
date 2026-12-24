"""Two launches that overlap leave the process's standard output as they found it.

The MCP stdio transport owns the wire, and its writer is separate from
`sys.stdout`. A launch that swaps `sys.stdout` for its whole duration restores
the stream it saw on entry; when two launches overlap, the second one restores
the stream the first had installed, and the process is left writing to stderr.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys
from types import SimpleNamespace

from harbor.models.trial.result import ExceptionInfo, TrialResult
from mcp.server.mcpserver.exceptions import ToolError
import pytest

from mcp_adapter.runtime import Runtime

TASKS = Path(__file__).resolve().parents[1] / "runtimes" / "trace_testbed" / "task"
MODEL = "bedrock/converse/global.openai.gpt-6.2-sol"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_overlapping_launches_do_not_change_standard_output(tmp_path, monkeypatch):
    second_is_running = asyncio.Event()
    runs_started = []
    trial = TrialResult.model_construct(
        trial_name="constraint-no-network__down",
        exception_info=ExceptionInfo.from_exception(RuntimeError("environment down")))

    class FakeJob:
        job_dir = tmp_path / "unused"

        @classmethod
        async def create(cls, config):
            job = cls()
            job.job_dir = Path(config.jobs_dir) / config.job_name
            job.job_dir.mkdir(parents=True, exist_ok=True)
            return job

        def on_trial_ended(self, hook) -> None:
            pass

        def on_agent_ended(self, hook) -> None:
            pass

        async def run(self):
            runs_started.append(self)
            if len(runs_started) == 1:
                await second_is_running.wait()  # the first launch ends first
            else:
                second_is_running.set()
                await asyncio.sleep(0.05)
            return SimpleNamespace(trial_results=[trial])

    monkeypatch.setattr("mcp_adapter.runtime.Job", FakeJob)
    for name, value in {
        "RS_MCP_TASKS_PARENT": str(TASKS), "RS_MCP_RUNS_ROOT": str(tmp_path / "runs"),
        "RS_MCP_COST_LIMIT_USD": "1.0", "AWS_BEARER_TOKEN_BEDROCK": "TOKEN",
        "AWS_REGION": "us-east-1", "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(name, value)
    runtime = Runtime.from_env()
    stdout_before = sys.stdout

    outcomes = await asyncio.gather(
        runtime.launch_task("constraint-no-network", MODEL),
        runtime.launch_task("constraint-no-network", MODEL),
        return_exceptions=True,
    )

    assert [type(outcome) for outcome in outcomes] == [ToolError, ToolError]
    assert sys.stdout is stdout_before
