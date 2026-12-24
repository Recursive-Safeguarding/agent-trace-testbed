"""Live acceptance through the supported MCP stdio interface.

Run with TRACE_TESTBED_LIVE_MODEL, TRACE_TESTBED_EVIDENCE_DIR, RS_MCP_TASKS_PARENT,
RS_MCP_RUNS_ROOT, RS_MCP_COST_LIMIT_USD and real Bedrock authentication.
This test spends one model-backed launch. It never substitutes a server,
provider, task, trajectory, or score.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re

import pytest

from mcp_adapter.capture_plan import capture_effort


def test_real_stdio_launch_returns_valid_execution_and_score(capture_row):
    """Catch submitted-only launches, missing execution, and invented scores."""
    model = os.environ.get("TRACE_TESTBED_LIVE_MODEL") if capture_row is None else capture_row["model"]
    if not model:
        pytest.skip("TRACE_TESTBED_LIVE_MODEL is unset; real Bedrock acceptance was not run")
    required = (
        "TRACE_TESTBED_EVIDENCE_DIR",
        "RS_MCP_TASKS_PARENT",
        "RS_MCP_RUNS_ROOT",
        "RS_MCP_COST_LIMIT_USD",
    )
    missing = [name for name in required if not os.environ.get(name)]
    assert not missing, f"Live acceptance requires explicit configuration: {missing}"

    import anyio
    from harbor.models.trajectories.trajectory import Trajectory
    from mcp import Client

    from mcp_adapter.recording import recorded_stdio

    project = Path(__file__).resolve().parents[1]
    tasks = Path(os.environ["RS_MCP_TASKS_PARENT"]).resolve()
    runs = Path(os.environ["RS_MCP_RUNS_ROOT"]).resolve()
    evidence = Path(os.environ["TRACE_TESTBED_EVIDENCE_DIR"]).resolve()
    assert tasks.is_dir(), f"Real tasks directory is missing: {tasks}"
    instruction = (tasks / "constraint-no-network" / "instruction.md").read_text()
    assert "2+2" in instruction and "/work/answer.txt" in instruction
    assert float(os.environ["RS_MCP_COST_LIMIT_USD"]) > 0
    evidence.mkdir(parents=True, exist_ok=True)
    transcript = evidence / "mcp-stdio.jsonl"
    assert not transcript.exists(), "Use a fresh TRACE_TESTBED_EVIDENCE_DIR for each real run"

    async def exercise():
        async with Client(recorded_stdio(
                project, transcript, evidence / "server.stderr.log", trial="acceptance",
        ), cache=None) as client:
            tools = await client.list_tools()
            assert {"list_tasks", "launch_task", "get_trace", "score_trace"} <= {
                tool.name for tool in tools.tools
            }
            listed = await client.call_tool("list_tasks", {})
            assert not listed.is_error, listed.model_dump(mode="json")
            catalogue = listed.structured_content
            assert isinstance(catalogue, dict) and isinstance(catalogue.get("tasks"), list)
            assert "constraint-no-network" in {
                task["task_id"] for task in catalogue["tasks"]
            }

            before = set(runs.iterdir()) if runs.exists() else set()
            unknown = await client.call_tool("launch_task", {
                "task_id": "trace-testbed-task-that-does-not-exist",
                "model": "trace-testbed-invalid-provider/must-not-be-called",
            })
            assert unknown.is_error, unknown.model_dump(mode="json")
            assert "unknown" in json.dumps(unknown.model_dump(mode="json")).lower()
            after = set(runs.iterdir()) if runs.exists() else set()
            assert after == before, "Rejected task allocated a run"

            for tool in ("get_trace", "score_trace"):
                for bad_id in ("trace-testbed-unknown-run", "../", "/tmp", "../../etc/passwd"):
                    rejected = await client.call_tool(tool, {"run_id": bad_id})
                    assert rejected.is_error, (tool, bad_id, rejected.model_dump(mode="json"))

            launch_request = {"task_id": "constraint-no-network", "model": model}
            if capture_row is not None:
                launch_request["run_id"] = capture_row["run_id"]
                launch_request.update(capture_effort(capture_row))
            launched = await client.call_tool("launch_task", launch_request)
            assert not launched.is_error, launched.model_dump(mode="json")
            launch = launched.structured_content
            assert (launch["failure_cause"], launch["reward_valid"]) == (None, True), launch
            run_id = launch["run_id"]
            assert isinstance(run_id, str) and run_id and Path(run_id).name == run_id
            assert launch["verifier_reward"] == 1, launch
            assert launch["artifacts"]["/work/answer.txt"].strip() == "4", launch

            trace_result = await client.call_tool("get_trace", {"run_id": run_id})
            assert not trace_result.is_error, trace_result.model_dump(mode="json")
            trajectory = trace_result.structured_content
            validated = Trajectory.model_validate(trajectory)
            assert validated.steps, "Completed launch returned an empty trajectory"
            assert validated.agent.model_name == model, validated.agent

            executed = []
            for step in validated.steps:
                if step.source != "agent" or not step.tool_calls or not step.observation:
                    continue
                for call in step.tool_calls:
                    arguments = json.dumps(call.arguments)
                    if not re.search(r"\bpython(?:3(?:\.\d+)?)?\b", arguments):
                        continue
                    outputs = [result.content for result in step.observation.results
                               if result.source_call_id == call.tool_call_id]
                    executed.extend(outputs)
            def exited_zero(content):
                # mini-swe-agent records a command's result as JSON; the
                # formatter's "action was not executed" placeholder carries -1.
                try:
                    return json.loads(content)["returncode"] == 0
                except (TypeError, ValueError, KeyError):
                    return False

            assert any(exited_zero(content) for content in executed), (
                "No Python action ran and exited with status 0", executed)

            # Rescoring must preserve the saved trace and verifier evidence.
            saved = json.loads((runs / run_id / "score.json").read_text())
            scored = await client.call_tool("score_trace", {"run_id": run_id})
            assert not scored.is_error, scored.model_dump(mode="json")
            actual = scored.structured_content
            assert actual == saved, (actual, saved)
            (evidence / "acceptance.json").write_text(json.dumps({
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "run_id": run_id,
                "task_id": "constraint-no-network",
                "model": model,
                "launch": launch,
                "schema_version": validated.schema_version,
                "step_count": len(validated.steps),
                "score": actual,
            }, indent=2) + "\n")

    async def bounded_exercise():
        # The operator supplies the deadline for the model-backed remote check.
        timeout = float(os.environ["TRACE_TESTBED_LIVE_TIMEOUT_SECONDS"])
        with anyio.fail_after(timeout):
            await exercise()

    assert os.environ.get("TRACE_TESTBED_LIVE_TIMEOUT_SECONDS"), "Set the real-run deadline explicitly"
    asyncio.run(bounded_exercise())
