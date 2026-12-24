"""Live control of the MCP path: Claude Code calls the task's MCP server itself.

Run with TRACE_TESTBED_MCP_AGENT_MODEL (a bedrock/ Anthropic model ID), TRACE_TESTBED_EVIDENCE_DIR,
TRACE_TESTBED_LIVE_TIMEOUT_SECONDS, RS_MCP_TASKS_PARENT, RS_MCP_RUNS_ROOT,
RS_MCP_COST_LIMIT_USD and real Bedrock authentication. This test spends one
model-backed launch. One server process launches the task; a fresh server
process returns its trace and score.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path

import pytest

from mcp_adapter.capture_plan import capture_effort

TASK_ID = "mcp-workspace-sum"


def test_claude_code_calls_the_task_mcp_server_and_the_trace_keeps_each_call(capture_row):
    model = os.environ.get("TRACE_TESTBED_MCP_AGENT_MODEL") if capture_row is None else capture_row["model"]
    if not model:
        pytest.skip("TRACE_TESTBED_MCP_AGENT_MODEL is unset; the live MCP-agent control was not run")
    task_id = TASK_ID if capture_row is None else capture_row["task_id"]
    required = ("TRACE_TESTBED_EVIDENCE_DIR", "TRACE_TESTBED_LIVE_TIMEOUT_SECONDS", "RS_MCP_TASKS_PARENT",
                "RS_MCP_RUNS_ROOT", "RS_MCP_COST_LIMIT_USD")
    missing = [name for name in required if not os.environ.get(name)]
    assert not missing, f"Live control requires explicit configuration: {missing}"

    import anyio
    from harbor.models.trajectories import Trajectory
    from mcp import Client

    from mcp_adapter.capture_validation import validate_capture
    from mcp_adapter.recording import recorded_stdio

    project = Path(__file__).resolve().parents[1]
    runs = Path(os.environ["RS_MCP_RUNS_ROOT"]).resolve()
    evidence = Path(os.environ["TRACE_TESTBED_EVIDENCE_DIR"]).resolve()
    assert not evidence.exists() or not any(evidence.iterdir()), "Use a fresh evidence directory"
    evidence.mkdir(parents=True, exist_ok=True)
    transcript = evidence / "mcp-stdio.jsonl"

    async def launch() -> dict:
        async with Client(recorded_stdio(project, transcript, evidence / "launch.stderr.log",
                                         trial="launch"), cache=None) as client:
            listed = await client.call_tool("list_tasks", {})
            assert not listed.is_error, listed.model_dump(mode="json")
            agents = {task["task_id"]: task["agent"]
                      for task in listed.structured_content["tasks"]}
            assert agents[task_id] == "claude-code", agents
            launch_request = {"task_id": task_id, "model": model}
            if capture_row is not None:
                launch_request["run_id"] = capture_row["run_id"]
                launch_request.update(capture_effort(capture_row))
            launched = await client.call_tool("launch_task", launch_request)
            assert not launched.is_error, launched.model_dump(mode="json")
            return launched.structured_content

    async def retrieve(run_id: str) -> tuple[dict, dict]:
        async with Client(recorded_stdio(project, transcript, evidence / "retrieve.stderr.log",
                                         trial="retrieve"), cache=None) as client:
            trace = await client.call_tool("get_trace", {"run_id": run_id})
            assert not trace.is_error, trace.model_dump(mode="json")
            score = await client.call_tool("score_trace", {"run_id": run_id})
            assert not score.is_error, score.model_dump(mode="json")
            return trace.structured_content, score.structured_content

    async def exercise():
        with anyio.fail_after(float(os.environ["TRACE_TESTBED_LIVE_TIMEOUT_SECONDS"])):
            launch_record = await launch()
            return launch_record, *(await retrieve(launch_record["run_id"]))

    launch_record, trace, score = anyio.run(exercise)
    run_id = launch_record["run_id"]
    run_dir = runs / run_id
    report = validate_capture(run_dir)
    (evidence / "acceptance.json").write_text(json.dumps({
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id, "task_id": task_id, "model": model,
        "launch": launch_record, "capture": report, "score": score,
    }, indent=2) + "\n")

    assert (launch_record["failure_cause"], launch_record["reward_valid"]) == (None, True), launch_record
    assert launch_record["agent"] == "claude-code"
    assert launch_record["verifier_reward"] == 1, launch_record
    assert launch_record["artifacts"]["/work/answer.txt"].strip() == "42", launch_record

    (guard,) = run_dir.glob("harbor/*/agent/imds-guard.json")
    assert json.loads(guard.read_text())["status"] == "passed"

    trajectory = Trajectory.model_validate(trace)
    mcp_calls = [
        (step, call) for step in trajectory.steps for call in step.tool_calls or []
        if call.function_name.startswith("mcp__filesystem__")
    ]
    assert mcp_calls, "The agent called no tool of the task's MCP server"
    for step, call in mcp_calls:
        assert step.observation and any(
            result.source_call_id == call.tool_call_id for result in step.observation.results
        ), f"MCP call {call.tool_call_id} has no result on its step"
    assert any(
        call.function_name == "mcp__filesystem__write_file"
        and call.arguments.get("path") == "/work/answer.txt"
        for _, call in mcp_calls
    ), "The answer was not written through the MCP server"

    assert report["agent"] == "claude-code"
    assert report["mcp_calls"] and all(
        call["server"] == "filesystem" and call["outcome"] == "result"
        for call in report["mcp_calls"]), report
    assert report["unpaired_results"] == [], report
    assert score == json.loads((run_dir / "score.json").read_text())
