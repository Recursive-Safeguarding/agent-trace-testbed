"""A run that was launched and has not finished is pending, not unknown.

While a launch is still going, its run directory holds no outcome record yet.
`get_trace` and `score_trace` report such a run as pending, so a caller polling a
chosen `run_id` can tell "this identifier was never launched" (a mistake to
correct) from "this launch has not finished" (wait).

The tests run a real `launch_task` against a stand-in for Harbor's `Job` at that
boundary (the stand-in the cancellation tests use), read the run while the job
is running, and then end the launch.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcp_adapter.errors import RunNotFoundError, RunPendingError
from mcp_adapter.server import build_server
from tests.test_mcp_launch_cancellation_record import CAPTURED_TRAJECTORY, running_launch

RUN_ID = "mcp-" + "1" * 32
NEVER_LAUNCHED = "mcp-" + "2" * 32


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
@pytest.mark.parametrize("retrieval", ["get_trace", "score_trace"])
async def test_a_running_launch_reads_as_pending(tmp_path, monkeypatch, retrieval):
    async with running_launch(tmp_path, monkeypatch, run_id=RUN_ID) as (runtime, launch, _runs):
        assert not launch.done()

        with pytest.raises(RunPendingError) as pending:
            getattr(runtime, retrieval)(RUN_ID)

    assert RUN_ID in str(pending.value)
    assert "has not finished" in str(pending.value)
    assert "Unknown" not in str(pending.value)


@pytest.mark.anyio
async def test_an_identifier_never_launched_stays_unknown(tmp_path, monkeypatch):
    async with running_launch(tmp_path, monkeypatch, run_id=RUN_ID) as (runtime, _launch, _runs):
        with pytest.raises(RunNotFoundError) as unknown:
            runtime.get_trace(NEVER_LAUNCHED)

    assert "Unknown" in str(unknown.value)
    assert not isinstance(unknown.value, RunPendingError)


@pytest.mark.anyio
async def test_a_cancelled_launch_stops_being_pending_and_serves_its_trace(tmp_path, monkeypatch):
    async with running_launch(tmp_path, monkeypatch, run_id=RUN_ID) as (runtime, launch, _runs):
        with pytest.raises(RunPendingError):
            runtime.get_trace(RUN_ID)

        launch.cancel()
        with pytest.raises(asyncio.CancelledError):
            await launch

        trace = runtime.get_trace(RUN_ID)

    assert trace == json.loads(CAPTURED_TRAJECTORY.read_text())


@pytest.mark.anyio
@pytest.mark.parametrize("tool", ["get_trace", "score_trace"])
async def test_the_mcp_tools_tell_the_caller_the_run_is_pending(tmp_path, monkeypatch, tool):
    async with running_launch(tmp_path, monkeypatch, run_id=RUN_ID):
        server = build_server()

        with pytest.raises(ToolError) as refused:
            await server.call_tool(tool, {"run_id": RUN_ID})

    assert "has not finished" in str(refused.value), str(refused.value)
    assert "Unknown" not in str(refused.value)
