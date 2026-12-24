"""Exercise a retained run through the real stdio MCP server."""

import asyncio
import json
import os
from pathlib import Path
import shutil
import sys

from jsonschema import validate
import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client


PROJECT = Path(__file__).resolve().parents[1]
RUN_ID = "mcp-f507e2b1ffa0407695d16a478eef2c70"


def test_retained_score_through_mcp():
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_adapter.server"],
        cwd=PROJECT,
        env={**os.environ,
             "RS_MCP_TASKS_PARENT": str(PROJECT / "runtimes/trace_testbed/task"),
             "RS_MCP_RUNS_ROOT": str(PROJECT / "evidence/trace-testbed-2026-10-29/captures-mcp-cohort"),
             "RS_MCP_COST_LIMIT_USD": "1"},
    )

    async def exercise():
        async with Client(stdio_client(parameters), cache=None) as client:
            trace = await client.call_tool("get_trace", {"run_id": RUN_ID})
            default = await client.call_tool("score_trace", {"run_id": RUN_ID})
            assert not default.is_error
            report = default.structured_content
            assert set(report) == {"trace", "trace_id", "task_verifier", "missing_evidence"}
            assert report["trace_id"] == RUN_ID
            assert report["trace"] == trace.structured_content
            saved_report = json.loads((
                PROJECT / "evidence/trace-testbed-2026-10-29/captures-mcp-cohort"
                / RUN_ID / "score.json"
            ).read_text())
            assert report == saved_report
            assert report["task_verifier"] == {"rewards": {"reward": 1.0}}
            assert report["missing_evidence"] == {}
            tools = await client.list_tools()
            schema = next(tool for tool in tools.tools if tool.name == "score_trace")
            validate({"run_id": RUN_ID}, schema.input_schema)
            # One policy for every tool: an argument a tool does not declare is
            # ignored by score_trace exactly as by get_trace.
            extra = {"run_id": RUN_ID, "not_an_argument": True}
            for name in ("get_trace", "score_trace"):
                answer = await client.call_tool(name, extra)
                assert not answer.is_error, name
            ignored = await client.call_tool("score_trace", extra)
            assert ignored.structured_content == report

    asyncio.run(exercise())



def _unchanged(trace: dict) -> None:
    pass


def _invalid_source(trace: dict) -> None:
    trace["steps"][0]["source"] = "invalid-source"


def _step_out_of_sequence(trace: dict) -> None:
    trace["steps"][0]["step_id"] = 999


@pytest.mark.parametrize(("change", "refused"), [
    (_unchanged, False), (_invalid_source, True), (_step_out_of_sequence, True),
], ids=["valid", "invalid-source", "step-out-of-sequence"])
def test_get_trace_returns_only_a_valid_atif_trace(tmp_path, change, refused):
    """A saved trace that is JSON but not valid ATIF is refused, not passed on."""
    runs = tmp_path / "runs"
    shutil.copytree(PROJECT / "evidence/trace-testbed-2026-10-29/captures-mcp-cohort" / RUN_ID,
                    runs / RUN_ID)
    path = runs / RUN_ID / "trajectory.json"
    trace = json.loads(path.read_text())
    change(trace)
    path.write_text(json.dumps(trace))
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_adapter.server"],
        cwd=PROJECT,
        env={**os.environ,
             "RS_MCP_TASKS_PARENT": str(PROJECT / "runtimes/trace_testbed/task"),
             "RS_MCP_RUNS_ROOT": str(runs),
             "RS_MCP_COST_LIMIT_USD": "1"},
    )

    async def exercise():
        async with Client(stdio_client(parameters), cache=None) as client:
            answer = await client.call_tool("get_trace", {"run_id": RUN_ID})
            assert answer.is_error is refused, answer
            if not refused:
                assert answer.structured_content == trace

    asyncio.run(exercise())
