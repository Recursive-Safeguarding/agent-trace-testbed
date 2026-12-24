"""A client-supplied run id lets an MCP-only client recover a cancelled launch.

A launch that is cancelled returns no response, so the caller needs the run id
before the launch starts. The caller may supply it, and malformed and
already-recorded ids are refused before any launch work starts.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import sys
import threading

from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.server.mcpserver.exceptions import ToolError

from mcp_adapter.runtime import Runtime

PROJECT = Path(__file__).resolve().parents[1]
RETAINED = "mcp-204aabc9f2ac4bbb88eef9482c1ab388"
AUTH = ("AWS_BEARER_TOKEN_BEDROCK", "AWS_REGION", "AWS_DEFAULT_REGION")


def server_parameters(runs_root: Path) -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_adapter.server"],
        cwd=PROJECT,
        env={**os.environ,
             "RS_MCP_TASKS_PARENT": str(PROJECT / "runtimes/trace_testbed/task"),
             "RS_MCP_RUNS_ROOT": str(runs_root),
             "RS_MCP_COST_LIMIT_USD": "1"},
    )


def copy_retained_run(runs_root: Path) -> None:
    source = PROJECT / "evidence/trace-testbed-2026-10-29/captures" / RETAINED
    retained = runs_root / RETAINED
    retained.mkdir(parents=True)
    for name in ("launch.json", "trajectory.json", "score.json", "scoring-task.toml"):
        shutil.copyfile(source / name, retained / name)
    shutil.copytree(source / "source" / "task", retained / "source" / "task")


def call(runs_root: Path, arguments: dict) -> dict:
    async def exercise():
        async with Client(stdio_client(server_parameters(runs_root)), cache=None) as client:
            result = await client.call_tool("launch_task", arguments)
            return result.model_dump(mode="json", by_alias=True)

    return asyncio.run(exercise())


def error_text(response: dict) -> str:
    assert response["isError"], response
    return response["content"][0]["text"]


def test_a_run_id_that_is_already_recorded_is_refused_before_launch(
        tmp_path, monkeypatch):
    # The folder's creation claims the id, so the launch gets that far: it holds
    # an authentication that nothing uses.
    for name, value in zip(AUTH, ("unused-token", "us-east-1", "us-east-1")):
        monkeypatch.setenv(name, value)
    runs_root = tmp_path / "runs"
    copy_retained_run(runs_root)
    response = call(runs_root, {
        "task_id": "constraint-no-network",
        "model": "bedrock/converse/global.openai.gpt-6.1-terra",
        "run_id": RETAINED,
    })
    assert "already recorded" in error_text(response)


def test_a_malformed_run_id_is_refused_before_launch(tmp_path, monkeypatch):
    for name in AUTH:
        monkeypatch.delenv(name, raising=False)
    runs_root = tmp_path / "runs"
    runs_root.mkdir()
    response = call(runs_root, {
        "task_id": "constraint-no-network",
        "model": "bedrock/converse/global.openai.gpt-6.1-terra",
        "run_id": "run-1",
    })
    message = error_text(response)
    assert "mcp-" in message and "32" in message, message


def test_a_free_well_formed_run_id_passes_the_id_checks(tmp_path, monkeypatch):
    """Without credentials the launch can only reach authentication, so an
    error about the missing token proves the supplied id itself was accepted."""
    for name in AUTH:
        monkeypatch.delenv(name, raising=False)
    runs_root = tmp_path / "runs"
    runs_root.mkdir()
    run_id = "mcp-" + "0" * 32
    response = call(runs_root, {
        "task_id": "constraint-no-network",
        "model": "bedrock/converse/global.openai.gpt-6.1-terra",
        "run_id": run_id,
    })
    assert "AWS_BEARER_TOKEN_BEDROCK" in error_text(response)
    assert not (runs_root / run_id).exists(), (
        "A refused launch must not allocate the run directory"
    )


def test_launches_that_receive_one_run_id_at_once_admit_exactly_one(tmp_path, monkeypatch):
    """Two servers on one runs folder can be handed the same id in the same instant.

    The creation of the run folder decides which launch is admitted; every other
    launch gets the refusal for an id that is already recorded. Only Harbor's Job
    is replaced, by one that ends the admitted launch at once.
    """
    class EndedJob:
        @staticmethod
        async def create(config):
            raise RuntimeError("the admitted launch ends here")

    monkeypatch.setattr("mcp_adapter.runtime.Job", EndedJob)
    runs_root = tmp_path / "runs"
    for name, value in {
        "RS_MCP_TASKS_PARENT": str(PROJECT / "runtimes/trace_testbed/task"),
        "RS_MCP_RUNS_ROOT": str(runs_root), "RS_MCP_COST_LIMIT_USD": "1",
        "AWS_BEARER_TOKEN_BEDROCK": "unused-token", "AWS_REGION": "us-east-1",
        "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(name, value)
    runtime = Runtime.from_env()
    run_id = "mcp-" + "1" * 32
    launches = 8
    together = threading.Barrier(launches)

    def launch():
        together.wait()
        try:
            asyncio.run(runtime.launch_task(
                "constraint-no-network", "bedrock/converse/global.openai.gpt-6.1-terra",
                run_id=run_id))
        except Exception as exc:
            return exc

    with ThreadPoolExecutor(launches) as pool:
        outcomes = [future.result() for future in [pool.submit(launch) for _ in range(launches)]]

    admitted = [outcome for outcome in outcomes if isinstance(outcome, ToolError)]
    refused = [outcome for outcome in outcomes
               if isinstance(outcome, ValueError) and "already recorded" in str(outcome)]
    assert (len(admitted), len(refused)) == (1, launches - 1), outcomes
    assert [path.name for path in runs_root.iterdir()] == [run_id]
