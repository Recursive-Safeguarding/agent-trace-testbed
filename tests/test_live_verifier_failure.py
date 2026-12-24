"""Explicit real-run control for retrieval of unsuccessful Harbor executions.

TRACE_TESTBED_FAILURE_CONTROL=1 authorizes this separate model-backed control. It uses
the supported task and a real missing dependency in its separate verifier.
The verifier then ends before it writes a reward, so Harbor records a failed
verification (`RewardFileNotFoundError`) and no reward. This control is not one
of the benchmark task repetitions.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import shutil
import sys
from uuid import uuid4

import pytest

from mcp_adapter.capture_plan import capture_effort


# The runs of this control are committed under the evidence tree's `captures`
# directory, and every path in its records is relative to that root: a record
# that names an absolute host path cannot travel with the delivered package.
SHIPPED_RUNS_DIR = "captures"


def write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def write_control_record(evidence: Path, task_id: str, model: str,
                         dependency: str, run_id: str) -> None:
    """The control's own record, in the layout the package carries."""
    write_json(evidence / "control.json", {
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "task_id": task_id, "model": model, "run_id": run_id,
        "runs_root": SHIPPED_RUNS_DIR,
        "control": "Missing Python dependency in the separate verifier",
        "missing_dependency": dependency,
        "benchmark_repetition": False,
    })


def write_native_evidence(evidence: Path, run_id: str, native: Path) -> None:
    """The native evidence of the failed run, with paths relative to the root."""
    native_traces = sorted(native.glob("*/agent/trajectory.json"))
    native_results = sorted(native.glob("*/result.json"))
    verifier_logs = sorted(
        path for path in native.glob("*/verifier/*") if path.is_file()
    )
    write_json(evidence / "native-evidence.json", {
        "run_id": run_id,
        "trace_paths": [str(path.relative_to(evidence)) for path in native_traces],
        "result_paths": [str(path.relative_to(evidence)) for path in native_results],
        "verifier_log_paths": [str(path.relative_to(evidence)) for path in verifier_logs],
    })


def test_unsuccessful_real_execution_remains_retrievable_through_mcp(capture_row):
    if os.environ.get("TRACE_TESTBED_FAILURE_CONTROL") != "1":
        pytest.skip("Set TRACE_TESTBED_FAILURE_CONTROL=1 to authorize the real failure control")

    required = (
        "TRACE_TESTBED_LIVE_MODEL", "TRACE_TESTBED_EVIDENCE_DIR", "TRACE_TESTBED_LIVE_TIMEOUT_SECONDS",
        "RS_MCP_TASKS_PARENT", "RS_MCP_RUNS_ROOT", "RS_MCP_COST_LIMIT_USD",
        "AWS_BEARER_TOKEN_BEDROCK", "AWS_REGION", "AWS_DEFAULT_REGION",
    )
    missing = [name for name in required if not os.environ.get(name)]
    assert not missing, f"The real failure control requires configuration: {missing}"
    deadline = float(os.environ["TRACE_TESTBED_LIVE_TIMEOUT_SECONDS"])
    cost_limit = float(os.environ["RS_MCP_COST_LIMIT_USD"])
    assert math.isfinite(deadline) and deadline > 0
    assert math.isfinite(cost_limit) and cost_limit > 0

    import anyio
    from harbor.models.trajectories.trajectory import Trajectory
    from harbor.models.trial.error_policy import policy_for
    from mcp import Client as MCP2Client
    from mcp.client.stdio import StdioServerParameters, stdio_client

    project = Path(__file__).resolve().parents[1]
    task_id = os.environ.get("TRACE_TESTBED_FAILURE_TASK_ID", "constraint-no-network") if capture_row is None else capture_row["task_id"]
    source_task = project / "runtimes" / "trace_testbed" / "task" / task_id
    model = os.environ["TRACE_TESTBED_LIVE_MODEL"] if capture_row is None else capture_row["model"]
    evidence = Path(os.environ["TRACE_TESTBED_EVIDENCE_DIR"]).resolve() / "failure-control"
    evidence.mkdir(parents=True, exist_ok=False)
    catalogue = evidence / "catalogue"
    task = catalogue / task_id
    shutil.copytree(source_task, task)
    verifier = task / "tests" / "test.sh"
    original_verifier = verifier.read_text()
    lines = original_verifier.splitlines()
    # The dependency is needed before the verdict: the import follows the reward directory's creation.
    directory_index = next(
        index for index, line in enumerate(lines) if line.startswith('mkdir -p "$__reward_dir"'))
    dependency = "trace_testbed_failure_control_missing_verifier_dependency"
    lines.insert(directory_index + 1, f"python -c 'import {dependency}' || exit $?")
    verifier.write_text("\n".join(lines) + "\n")
    (evidence / "original-verifier.sh").write_text(original_verifier)

    runs = (
        Path(os.environ["RS_MCP_RUNS_ROOT"]).resolve()
        / f"trace-testbed-failure-control-{uuid4().hex}"
    )
    environment = dict(os.environ)
    environment.update({
        "RS_MCP_TASKS_PARENT": str(catalogue), "RS_MCP_RUNS_ROOT": str(runs),
    })
    parameters = StdioServerParameters(
        command=sys.executable, args=["-m", "mcp_adapter.server"],
        cwd=project, env=environment,
    )

    # The launch is asked for this id, and the control's record names it before the
    # launch starts: a lost reply does not lose the run.
    run_id = "mcp-" + uuid4().hex if capture_row is None else capture_row["run_id"]
    write_control_record(evidence, task.name, model, dependency, run_id)

    async def call(client, name, arguments):
        write_json(evidence / f"{name}.request.json", {
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "tool": name, "arguments": arguments,
        })
        try:
            result = await client.call_tool(name, arguments)
        except Exception as exc:
            write_json(evidence / f"{name}.error.json", {
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "error_type": type(exc).__name__,
            })
            raise
        write_json(evidence / f"{name}.response.json", result.model_dump(mode="json"))
        return result

    def retain_runs():
        allocated = sorted(runs.glob("mcp-*")) if runs.exists() else []
        retained = evidence / SHIPPED_RUNS_DIR
        retained.mkdir(exist_ok=True)
        for run in allocated:
            destination = retained / run.name
            if not destination.exists():
                shutil.copytree(run, destination)
        write_json(evidence / "allocated-runs.json", {
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "run_ids": [run.name for run in allocated],
        })
        return allocated

    @asynccontextmanager
    async def transport():
        with (evidence / "server.stderr.log").open("w") as stderr:
            async with stdio_client(parameters, errlog=stderr) as streams:
                yield streams

    async def exercise():
        with anyio.fail_after(deadline):
            async with MCP2Client(transport(), cache=None) as client:
                # The documented response of this control is a completed launch
                # with verifier reward 0; any exception is retained as evidence
                # by the finally block and then propagates.
                try:
                    launch_response = await call(client, "launch_task", {
                        "task_id": task.name, "model": model, "run_id": run_id, **capture_effort(capture_row),
                    })
                finally:
                    allocated = retain_runs()

                assert launch_response is not None and not launch_response.is_error, (
                    f"The launch must complete with its failed verifier, not error; "
                    f"see {evidence}"
                )
                launch = launch_response.structured_content
                assert f"No module named '{dependency}'" in launch["verifier_output"], launch
                # A verifier that ends without a verdict leaves no reward: Harbor records a
                # failed verification, which is not a measured zero.
                assert launch["verifier_reward"] is None, launch
                assert launch["reward_valid"] is False, launch
                assert launch["failure_cause"] == policy_for("RewardFileNotFoundError").cause.value, launch

                if [run.name for run in allocated] != [run_id]:
                    pytest.fail(
                        f"Expected one real execution, {run_id}; see {evidence / 'allocated-runs.json'}"
                    )
                retrieved = await call(client, "get_trace", {"run_id": run_id})

        retained_run = evidence / SHIPPED_RUNS_DIR / run_id
        native = retained_run / "harbor"
        native_traces = sorted(native.glob("*/agent/trajectory.json"))
        native_results = sorted(native.glob("*/result.json"))
        verifier_logs = sorted(
            path for path in native.glob("*/verifier/*") if path.is_file()
        )
        write_native_evidence(evidence, run_id, native)

        assert len(native_traces) == 1, "The real execution did not retain one native ATIF trace"
        assert len(native_results) == 1, "The real execution did not retain one native trial result"
        native_trace = Trajectory.model_validate_json(native_traces[0].read_text())
        assert native_trace.steps, "The failed execution's native trajectory is empty"
        trial_config = json.loads((native_results[0].parent / "config.json").read_text())
        assert trial_config["agent"]["model_name"] == model
        if task_id.startswith("mcp-"):
            sessions = list(native.glob("*/agent/sessions/projects/*/*.jsonl"))
            assert len(sessions) == 1
            events = [json.loads(line) for line in sessions[0].read_text().splitlines() if line.strip()]
            observed_models = {
                event["message"]["model"] for event in events
                if not event.get("isSidechain") and isinstance(event.get("message"), dict)
                and event["message"].get("model")
            }
            assert native_trace.agent.model_name in observed_models
        else:
            assert native_trace.agent.model_name == model
        assert any(
            step.source == "agent" and step.tool_calls and step.observation
            and any(
                observation.source_call_id == invocation.tool_call_id
                for invocation in step.tool_calls
                for observation in step.observation.results
            )
            for step in native_trace.steps
        ), "The retained trace contains no executed agent action with its observation"

        assert [path for path in verifier_logs if path.name == "reward.txt"] == [], (
            "The verifier that ended before its verdict wrote a reward file")
        diagnostics = "\n".join(path.read_text(errors="replace") for path in verifier_logs)
        assert "ModuleNotFoundError" in diagnostics and dependency in diagnostics, (
            "The verifier did not execute the intended missing-dependency control"
        )
        trial = json.loads(native_results[0].read_text())
        assert not (trial.get("verifier_result") or {}).get("rewards"), trial.get("verifier_result")
        assert (trial.get("exception_info") or {}).get("exception_type") == "RewardFileNotFoundError", (
            "The native trial did not record a failed verification"
        )

        assert not retrieved.is_error, (
            "A real unsuccessful execution has a nonempty native trajectory, "
            f"but get_trace refused it; retained evidence: {evidence}"
        )
        returned_trace = Trajectory.model_validate(retrieved.structured_content)
        assert returned_trace.model_dump(mode="json") == native_trace.model_dump(mode="json")
        if task_id.startswith("mcp-"):
            from mcp_adapter.capture_validation import validate_capture

            capture = validate_capture(retained_run)
            assert capture["agent"] == "claude-code", capture
            assert any(call["outcome"] == "result" for call in capture["mcp_calls"]), capture

    asyncio.run(exercise())
