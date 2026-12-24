"""Retrieve the loud record of a launch that failed before any trial ran.

The fixture is a failure the system produces: a task whose compose file is
broken, so the environment build fails after the run directory and the durable
source snapshot exist and before any trial executes.

With TRACE_TESTBED_FAILED_LAUNCH_CONTROL=1 the test produces the capture itself through
the real server; otherwise it consumes the capture named by
TRACE_TESTBED_FAILED_CAPTURE_RUN_ROOT and TRACE_TESTBED_FAILED_CAPTURE_RUN_ID. Either way it then
asserts only what the real record holds: the launch failed loudly with its
true cause at every layer, no completion record was invented, and retrieval
through the protocol refuses honestly instead of fabricating a trace.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sys
from uuid import uuid4

import pytest

from mcp_adapter.capture_plan import capture_effort

PROJECT = Path(__file__).resolve().parents[1]
MODEL = "bedrock/converse/global.openai.gpt-6.2-sol"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write(path: Path, value) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def _tool_text(response) -> str:
    return " ".join(part.text for part in response.content if hasattr(part, "text"))


def test_failed_launch_keeps_its_loud_record_and_refuses_invented_retrieval(capture_row):
    produce = os.environ.get("TRACE_TESTBED_FAILED_LAUNCH_CONTROL") == "1"
    captured_root = os.environ.get("TRACE_TESTBED_FAILED_CAPTURE_RUN_ROOT")
    captured_id = os.environ.get("TRACE_TESTBED_FAILED_CAPTURE_RUN_ID")
    if not produce and not (captured_root and captured_id):
        pytest.skip(
            "Set TRACE_TESTBED_FAILED_LAUNCH_CONTROL=1 to produce the failed-launch capture, "
            "or point TRACE_TESTBED_FAILED_CAPTURE_RUN_ROOT/_ID at one")
    required = ("TRACE_TESTBED_EVIDENCE_DIR", "TRACE_TESTBED_LIVE_TIMEOUT_SECONDS",
                "RS_MCP_TASKS_PARENT", "RS_MCP_COST_LIMIT_USD")
    missing = [name for name in required if not os.environ.get(name)]
    assert not missing, f"Explicit retrieval configuration is missing: {missing}"
    timeout = float(os.environ["TRACE_TESTBED_LIVE_TIMEOUT_SECONDS"])
    assert math.isfinite(timeout) and timeout > 0

    from mcp import Client
    from mcp.client.stdio import StdioServerParameters, stdio_client

    project = PROJECT
    tasks = Path(os.environ["RS_MCP_TASKS_PARENT"]).resolve(strict=True)
    evidence = Path(os.environ["TRACE_TESTBED_EVIDENCE_DIR"]).resolve()
    assert not evidence.exists() or not any(evidence.iterdir()), "Use a fresh evidence directory"
    evidence.mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def transport(runs_root: Path):
        environment = dict(os.environ)
        environment["RS_MCP_RUNS_ROOT"] = str(runs_root)
        parameters = StdioServerParameters(
            command=sys.executable, args=["-m", "mcp_adapter.server"],
            cwd=project, env=environment)
        with (evidence / "server.stderr.log").open("w") as stderr:
            async with stdio_client(parameters, errlog=stderr) as streams:
                yield streams

    record = {"observed_at": _now(), "requests": {}, "responses": {}, "exceptions": []}

    def persist():
        (evidence / "retrieval.json").write_text(json.dumps(record, indent=2) + "\n")

    from anyio import fail_after as anyio_fail_after

    model = MODEL if capture_row is None else capture_row["model"]
    task_id = "constraint-no-network" if capture_row is None else capture_row["task_id"]

    async def outer():
        if produce:
            # Produce through a producer session, then retrieve through a fresh one.
            from mcp import Client as MCPClient
            from mcp.client.stdio import StdioServerParameters as SP, stdio_client as sc
            catalogue = evidence / "catalogue"
            catalogue.mkdir(exist_ok=True)
            task = catalogue / task_id
            if not task.exists():
                shutil.copytree(tasks / task_id, task)
            compose = task / "environment" / "docker-compose.yaml"
            with compose.open("a") as broken:
                broken.write("not-a-compose-file: [\n")
            run_id = "mcp-" + uuid4().hex if capture_row is None else capture_row["run_id"]
            produced_runs = evidence / "produced-runs"
            produced_runs.mkdir(exist_ok=True)
            environment = dict(os.environ)
            environment.update({
                "RS_MCP_RUNS_ROOT": str(produced_runs),
                "RS_MCP_TASKS_PARENT": str(catalogue),
            })
            parameters = SP(command=sys.executable, args=["-m", "mcp_adapter.server"],
                            cwd=project, env=environment)
            _write(evidence / "control.json", {
                "observed_at": _now(), "control": "Broken compose file in the task environment",
                "task_id": task.name, "model": model, "run_id": run_id,
                "runs_root": str(produced_runs)})
            with (evidence / "producer.stderr.log").open("w") as stderr:
                # The client takes the transport itself and enters it; handing
                # it the already-entered streams is a TypeError.
                async with MCPClient(sc(parameters, errlog=stderr), cache=None) as producer:
                    launched = await producer.call_tool("launch_task", {
                        "task_id": task.name, "model": model, "run_id": run_id, **capture_effort(capture_row)})
                    _write(evidence / "launch_task.response.json",
                           launched.model_dump(mode="json", by_alias=True))
                    assert launched.is_error, (
                        "the broken environment must fail the launch loudly; "
                        f"the caller received: {_tool_text(launched)[:300]}")
            record["captured_run_id"] = run_id
            record["runs_root"] = str(produced_runs)
        else:
            record["captured_run_id"] = captured_id
            record["runs_root"] = str(Path(captured_root).resolve(strict=True))
        run = Path(record["runs_root"]) / record["captured_run_id"]

        def inventory():
            return {path.relative_to(run).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in run.glob("**/*") if path.is_file()}

        record["source_hashes_before"] = inventory()
        persist()
        with anyio_fail_after(timeout):
            async with Client(transport(Path(record["runs_root"])), cache=None) as client:
                for tool in ("get_trace", "score_trace"):
                    record["requests"][tool] = {"method": "tools/call", "params": {
                        "name": tool, "arguments": {"run_id": record["captured_run_id"]}}}
                    response = await client.call_tool(tool, {"run_id": record["captured_run_id"]})
                    record["responses"][tool] = response.model_dump(mode="json", by_alias=True)
                    persist()
        record["source_hashes_after"] = inventory()
        record["historical_files_unchanged"] = (
            record["source_hashes_after"] == record["source_hashes_before"])
        record["finished_at"] = _now()
        persist()

    asyncio.run(outer())

    run = Path(record["runs_root"]) / record["captured_run_id"]
    assert record["historical_files_unchanged"], "Historical run files changed during retrieval"
    # The loud record: the failure with its real cause, and no invented completion.
    launch_error = json.loads((run / "launch_error.json").read_text())
    assert launch_error["run_id"] == record["captured_run_id"]
    causes = launch_error.get("sub_exceptions") or []
    assert causes, f"the real cause is missing from launch_error.json: {launch_error}"
    assert all(cause.get("message") for cause in causes), causes
    assert any(cause.get("type") == "ParserError" for cause in causes), (
        f"malformed Compose was not the launch cause: {causes}")
    assert not (run / "launch.json").exists(), "a failed launch has no completion record"
    assert (run / "source_identity.json").is_file(), "the durable source snapshot is missing"
    # The caller saw the same failure, not a wrapper alone.
    producer_response = evidence / "launch_task.response.json"
    if producer_response.is_file():
        response = json.loads(producer_response.read_text())
        assert response.get("isError") is True, response
        text = " ".join(part.get("text", "") for part in response.get("content", []))
        assert any(cause["type"] in text for cause in causes), (
            f"the caller saw no underlying cause: {text[:300]}")
    # Retrieval refuses honestly: no invented trace, no invented score.
    for tool in ("get_trace", "score_trace"):
        response = record["responses"][tool]
        assert response.get("isError") is True, (
            f"{tool} must refuse a run with no {tool.split('_')[1]}, not invent one; "
            f"evidence: {evidence}")
