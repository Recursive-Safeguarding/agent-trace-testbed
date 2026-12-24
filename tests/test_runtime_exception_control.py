"""A model call that fails is recorded at every layer, and no model is named as having answered.

A well-formed but nonexistent model id passes the server's format validation,
reaches the agent, and fails the agent's first model call. What the system does with such
a launch is the contract in mcp_adapter/README.md ("Completed job with
`outcome: "failed"`"): Harbor completes the trial with the agent's exception
recorded, the launch returns `outcome: "failed"`, the exception and Harbor's
reading of it, and the run stays retrievable. "The trial completed" is not
"a model answered", so the control reads the records for the second question:

- the caller's launch result names the requested model id, the failure and the
  provider's own error;
- the native record carries the requested id (`info.config.model.model_name`),
  the exception class as its exit status and no assistant message;
- the ATIF trace (`get_trace`) carries the requested id as `agent.model_name`,
  no agent step and no completion tokens;
- `score_trace` returns the report the launch saved.

TRACE_TESTBED_EXCEPTION_CONTROL=1 authorizes the real launch. If any assistant message
or agent step ever appears for the nonexistent id, this test fails AND names
the model that answered, because that would mean another model was silently
substituted.

That control fails at the first model call, before the agent has done anything.
The second test below makes the run end in an exception after one genuine, completed tool
action, and requires that the executed prefix and an explicit failure record
survive real finalisation and are served by a fresh server process.

The mechanism is mini-swe-agent's own `agent.step_limit` (2.4.6,
`minisweagent/agents/default.py`): once the agent has made that many model
calls, its next `query()` raises `LimitsExceeded`, and the run loop records the
exception as the run's exit status.

The last two tests are the Claude Code controls: a turn limit after an executed
MCP action, and a nonexistent model id, which Claude Code reports as an agent
message carrying the provider's refusal. TRACE_TESTBED_EXCEPTION_CONTROL=1 with
TRACE_TESTBED_MCP_AGENT_MODEL set authorizes them.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
from uuid import uuid4

import pytest

from mcp_adapter.capture_plan import capture_effort

PROJECT = Path(__file__).resolve().parents[1]
MODEL = "bedrock/converse/global.openai.gpt-6.2-sol-nonexistent"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write(path: Path, value) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def _tool_text(response) -> str:
    return " ".join(part.text for part in response.content if hasattr(part, "text"))


def test_a_nonexistent_model_is_recorded_as_a_failed_launch_that_no_model_answered(capture_row):
    if os.environ.get("TRACE_TESTBED_EXCEPTION_CONTROL") != "1":
        pytest.skip("Set TRACE_TESTBED_EXCEPTION_CONTROL=1 to authorize the real exception control")
    required = ("TRACE_TESTBED_EVIDENCE_DIR", "TRACE_TESTBED_LIVE_TIMEOUT_SECONDS",
                "RS_MCP_TASKS_PARENT", "RS_MCP_RUNS_ROOT",
                "AWS_BEARER_TOKEN_BEDROCK", "AWS_REGION", "AWS_DEFAULT_REGION")
    missing = [name for name in required if not os.environ.get(name)]
    assert not missing, f"The real exception control requires configuration: {missing}"
    timeout = float(os.environ["TRACE_TESTBED_LIVE_TIMEOUT_SECONDS"])
    assert math.isfinite(timeout) and timeout > 0

    import anyio
    from mcp import Client

    from mcp_adapter.recording import recorded_stdio

    project = PROJECT
    evidence = Path(os.environ["TRACE_TESTBED_EVIDENCE_DIR"]).resolve()
    assert not evidence.exists() or not any(evidence.iterdir()), "Use a fresh evidence directory"
    evidence.mkdir(parents=True, exist_ok=True)
    model = MODEL if capture_row is None else capture_row["model"]
    task_id = "constraint-no-network" if capture_row is None else capture_row["task_id"]
    run_id = "mcp-" + uuid4().hex if capture_row is None else capture_row["run_id"]
    row = {"observed_at": _now(), "run_id": run_id, "model": model}
    destination = evidence / "exception.json"

    def persist():
        _write(destination, row)

    persist()

    async def exercise():
        with anyio.fail_after(timeout):
            async with Client(recorded_stdio(project, evidence / "mcp-stdio.jsonl",
                                             evidence / "server.stderr.log",
                                             trial="exception-control"), cache=None) as client:
                listed = await client.call_tool("list_tasks", {})
                row["catalogue"] = not listed.is_error
                persist()
                launched = await client.call_tool("launch_task", {
                    "task_id": task_id, "model": model, "run_id": run_id, **capture_effort(capture_row)})
                row["launch_is_error"] = launched.is_error
                row["launch"] = launched.structured_content
                row["caller_received"] = _tool_text(launched)[:400]
                persist()
                trace = await client.call_tool("get_trace", {"run_id": run_id})
                row["get_trace_is_error"] = trace.is_error
                row["trace"] = trace.structured_content
                score = await client.call_tool("score_trace", {"run_id": run_id})
                row["score_trace_is_error"] = score.is_error
                row["score"] = score.structured_content
                persist()

    asyncio.run(exercise())

    runs = Path(os.environ["RS_MCP_RUNS_ROOT"]).resolve()
    run = runs / run_id
    row["retained_records"] = sorted(path.name for path in run.iterdir()) if run.is_dir() else []
    natives = sorted(run.glob("harbor/*/agent/mini-swe-agent.trajectory.json"))
    native = json.loads(natives[0].read_text()) if len(natives) == 1 else None
    if native is not None:
        row["native_model"] = native["info"]["config"]["model"]["model_name"]
        row["native_exit_status"] = native["info"].get("exit_status")
        row["native_assistant_messages"] = sum(
            1 for message in native["messages"] if message.get("role") == "assistant")
    persist()

    assert row["catalogue"] is True, row
    # The contract: a completed trial whose agent failed is a failed launch with
    # the failure in it, and nothing here may say a model answered.
    assert not row["launch_is_error"], row["caller_received"]
    launch = row["launch"]
    assert launch["outcome"] == "failed", launch
    assert launch["model"] == model, launch
    assert launch["verifier_reward"] == 0.0 and "/work/answer.txt" in launch["missing_artifacts"], launch
    failure = launch["exception_info"]
    assert failure and failure["exception_type"] == "NonZeroAgentExitCodeError", launch
    assert "BadRequestError" in failure["exception_message"], (
        "the provider's own error is missing from what the caller received: "
        f"{failure['exception_message'][-600:]}")
    assert (launch["failure_cause"], launch["reward_valid"]) == ("unclassified", False), launch
    assert "launch.json" in row["retained_records"] and "launch_error.json" not in row["retained_records"], row
    assert native is not None, f"expected one native record, found {len(natives)}"
    assert row["native_model"] == model, (
        f"the native record names {row['native_model']!r} where {model!r} was requested")
    assert row["native_exit_status"] == "BadRequestError", row["native_exit_status"]
    assert row["native_assistant_messages"] == 0, (
        "a model answered the nonexistent id, which means another model was substituted: "
        f"{[m for m in native['messages'] if m.get('role') == 'assistant'][:1]}")
    assert not row["get_trace_is_error"], row
    trace = row["trace"]
    assert trace["agent"]["model_name"] == model, trace["agent"]
    assert [step["source"] for step in trace["steps"] if step["source"] == "agent"] == [], trace["steps"]
    assert (trace.get("final_metrics") or {}).get("total_completion_tokens") == 0, trace.get("final_metrics")
    assert not row["score_trace_is_error"], row
    assert row["score"] == json.loads((run / "score.json").read_text()), (
        "score_trace did not return the report the launch saved")



STEP_LIMIT_TASK = "underspec-fix-import"


def test_a_run_that_hits_its_step_limit_after_one_real_tool_action_keeps_the_prefix(monkeypatch, capture_row):
    """The run ends in `LimitsExceeded` after exactly one executed tool action.

    The agent makes one model call, its tool action runs and returns, and the
    next query raises. Real finalisation then runs: Harbor converts the native
    record, the verifier grades the unfinished task, and the launch retains the
    trace. A fresh server process, which shares nothing with the one that ran the
    launch, serves the trace and the score from the run store.

    If the agent submits in its first step, it never reaches the limit and the
    control is invalid, not failed; the assertion says so.
    """
    if os.environ.get("TRACE_TESTBED_EXCEPTION_CONTROL") != "1":
        pytest.skip("Set TRACE_TESTBED_EXCEPTION_CONTROL=1 to authorize the real exception control")
    required = ("TRACE_TESTBED_EVIDENCE_DIR", "TRACE_TESTBED_LIVE_TIMEOUT_SECONDS", "TRACE_TESTBED_LIVE_MODEL",
                "RS_MCP_TASKS_PARENT", "RS_MCP_RUNS_ROOT",
                "AWS_BEARER_TOKEN_BEDROCK", "AWS_REGION", "AWS_DEFAULT_REGION")
    missing = [name for name in required if not os.environ.get(name)]
    assert not missing, f"The real exception control requires configuration: {missing}"
    timeout = float(os.environ["TRACE_TESTBED_LIVE_TIMEOUT_SECONDS"])
    assert math.isfinite(timeout) and timeout > 0
    model = os.environ["TRACE_TESTBED_LIVE_MODEL"] if capture_row is None else capture_row["model"]

    import anyio
    from mcp import Client

    from mcp_adapter.recording import recorded_stdio

    # A sibling of TRACE_TESTBED_EVIDENCE_DIR, so that this control and the first-call
    # control above each find a fresh directory whichever runs first.
    base = Path(os.environ["TRACE_TESTBED_EVIDENCE_DIR"]).resolve()
    evidence = base.with_name(base.name + "-step-limit")
    assert not evidence.exists() or not any(evidence.iterdir()), "Use a fresh evidence directory"
    evidence.mkdir(parents=True, exist_ok=True)
    run_id = "mcp-" + uuid4().hex if capture_row is None else capture_row["run_id"]
    row = {"observed_at": _now(), "run_id": run_id, "model": model, "task_id": STEP_LIMIT_TASK if capture_row is None else capture_row["task_id"],
           "step_limit": 1}
    destination = evidence / "step-limit.json"

    def persist():
        _write(destination, row)

    persist()

    async def launch():
        monkeypatch.setenv("RS_MCP_STEP_LIMIT", "1")
        with anyio.fail_after(timeout):
            async with Client(recorded_stdio(PROJECT, evidence / "mcp-stdio-launch.jsonl",
                                             evidence / "server-launch.stderr.log",
                                             trial="step-limit-launch"), cache=None) as client:
                launched = await client.call_tool("launch_task", {
                    "task_id": row["task_id"], "model": model, "run_id": run_id, **capture_effort(capture_row)})
                row["launch_is_error"] = launched.is_error
                row["launch"] = launched.structured_content
                row["caller_received"] = _tool_text(launched)[:400]
                persist()

    async def retrieve_from_a_fresh_server():
        monkeypatch.delenv("RS_MCP_STEP_LIMIT")
        with anyio.fail_after(timeout):
            async with Client(recorded_stdio(PROJECT, evidence / "mcp-stdio-retrieval.jsonl",
                                             evidence / "server-retrieval.stderr.log",
                                             trial="step-limit-retrieval"), cache=None) as client:
                trace = await client.call_tool("get_trace", {"run_id": run_id})
                row["get_trace_is_error"] = trace.is_error
                row["trace"] = trace.structured_content
                score = await client.call_tool("score_trace", {"run_id": run_id})
                row["score_trace_is_error"] = score.is_error
                row["score"] = score.structured_content
                persist()

    asyncio.run(launch())
    asyncio.run(retrieve_from_a_fresh_server())

    run = Path(os.environ["RS_MCP_RUNS_ROOT"]).resolve() / run_id
    row["retained_records"] = sorted(path.name for path in run.iterdir()) if run.is_dir() else []
    natives = sorted(run.glob("harbor/*/agent/mini-swe-agent.trajectory.json"))
    assert len(natives) == 1, f"expected one native record, found {len(natives)}: {row['retained_records']}"
    native = json.loads(natives[0].read_text())
    messages = native["messages"]
    row["native_exit_status"] = native["info"].get("exit_status")
    row["native_api_calls"] = native["info"]["model_stats"]["api_calls"]
    row["native_roles"] = [message.get("role") for message in messages]
    persist()

    assert not row["launch_is_error"], row["caller_received"]
    assert row["native_exit_status"] != "Submitted", (
        "INVALID CONTROL: the agent submitted in its first step and never reached the "
        f"limit; run it again ({run_id})")
    # The failure record: the agent's own exit status, the configuration that
    # caused it, and the exit message.
    assert row["native_exit_status"] == "LimitsExceeded", row["native_exit_status"]
    assert native["info"]["config"]["agent"]["step_limit"] == 1, native["info"]["config"]["agent"]
    assert row["native_api_calls"] == 1, row["native_api_calls"]
    assert messages[-1]["role"] == "exit" and messages[-1]["extra"]["exit_status"] == "LimitsExceeded"
    # The prefix: one assistant message with a tool call, then its result - a
    # command that returned (an integer exit status), not the not-executed placeholder.
    assert row["native_roles"][:2] == ["system", "user"], row["native_roles"]
    assistants = [m for m in messages if m.get("role") == "assistant"]
    assert len(assistants) == 1 and assistants[0].get("tool_calls"), row["native_roles"]
    results = [m for m in messages if m.get("role") == "tool"]
    assert len(results) == len(assistants[0]["tool_calls"]) >= 1, row["native_roles"]
    for result in results:
        outcome = json.loads(result["content"])
        assert isinstance(outcome["returncode"], int) and "exception_info" not in outcome, (
            f"the tool action did not complete: {outcome}")
    # The launch finished normally and says the task was not done.
    launch = row["launch"]
    assert launch["outcome"] == "failed", launch
    assert launch["verifier_reward"] == 0.0, launch
    assert "launch.json" in row["retained_records"] and "launch_error.json" not in row["retained_records"]
    # Real finalisation produced a trace that a fresh server serves.
    assert not row["get_trace_is_error"], row
    agent_steps = [step for step in row["trace"]["steps"] if step["source"] == "agent"]
    assert len(agent_steps) == 1 and agent_steps[0]["tool_calls"], row["trace"]["steps"]
    observed = agent_steps[0]["observation"]["results"]
    assert observed and "action was not executed" not in json.dumps(observed), observed
    assert not row["score_trace_is_error"], row
    assert row["score"] == json.loads((run / "score.json").read_text()), (
        "score_trace did not return the report the launch saved")


def test_claude_code_turn_limit_retains_an_executed_mcp_action(monkeypatch, capture_row):
    model = os.environ.get("TRACE_TESTBED_MCP_AGENT_MODEL") if capture_row is None else capture_row["model"]
    if os.environ.get("TRACE_TESTBED_EXCEPTION_CONTROL") != "1" or not model:
        pytest.skip("Set TRACE_TESTBED_EXCEPTION_CONTROL and TRACE_TESTBED_MCP_AGENT_MODEL for this live control")
    required = ("TRACE_TESTBED_EVIDENCE_DIR", "TRACE_TESTBED_LIVE_TIMEOUT_SECONDS", "RS_MCP_TASKS_PARENT",
                "RS_MCP_RUNS_ROOT", "RS_MCP_COST_LIMIT_USD", "AWS_BEARER_TOKEN_BEDROCK", "AWS_REGION",
                "AWS_DEFAULT_REGION")
    missing = [name for name in required if not os.environ.get(name)]
    assert not missing, f"The real exception control requires configuration: {missing}"

    import anyio
    from mcp import Client

    from mcp_adapter.capture_validation import validate_capture
    from mcp_adapter.recording import recorded_stdio

    base = Path(os.environ["TRACE_TESTBED_EVIDENCE_DIR"]).resolve()
    evidence = base.with_name(base.name + "-claude-turn-limit")
    evidence.mkdir(parents=True, exist_ok=False)
    run_id = "mcp-" + uuid4().hex if capture_row is None else capture_row["run_id"]
    row = {"observed_at": _now(), "run_id": run_id, "model": model,
           "task_id": "mcp-workspace-sum" if capture_row is None else capture_row["task_id"], "turn_limit": 2}
    destination = evidence / "turn-limit.json"
    _write(destination, row)
    monkeypatch.setenv("RS_MCP_STEP_LIMIT", "2")

    async def exercise():
        with anyio.fail_after(float(os.environ["TRACE_TESTBED_LIVE_TIMEOUT_SECONDS"])):
            async with Client(recorded_stdio(PROJECT, evidence / "launch.jsonl",
                                             evidence / "launch.stderr.log",
                                             trial="claude-turn-limit"), cache=None) as client:
                launch = await client.call_tool("launch_task", {
                    "task_id": row["task_id"], "model": model, "run_id": run_id, **capture_effort(capture_row)})
                row["launch"] = launch.structured_content
                row["launch_is_error"] = launch.is_error
                row["launch_text"] = _tool_text(launch)[:400]
                _write(destination, row)
            monkeypatch.delenv("RS_MCP_STEP_LIMIT")
            async with Client(recorded_stdio(PROJECT, evidence / "retrieve.jsonl",
                                             evidence / "retrieve.stderr.log",
                                             trial="claude-turn-limit-retrieval"), cache=None) as client:
                trace = await client.call_tool("get_trace", {"run_id": run_id})
                score = await client.call_tool("score_trace", {"run_id": run_id})
                row["trace_is_error"] = trace.is_error
                row["score_is_error"] = score.is_error
                row["trace"] = trace.structured_content
                row["score"] = score.structured_content
                _write(destination, row)

    asyncio.run(exercise())
    run = Path(os.environ["RS_MCP_RUNS_ROOT"]).resolve() / run_id
    assert not row["launch_is_error"], row["launch_text"]
    launch = row["launch"]
    assert launch["outcome"] == "failed", launch
    failure = launch["exception_info"]
    assert failure and failure["exception_type"].endswith("Error"), launch
    (stream,) = run.glob("harbor/*/agent/claude-code.txt")
    events = []
    for line in stream.read_text().splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    assert any(event.get("type") == "result" and event.get("is_error") is True
               and event.get("subtype") == "error_max_turns" for event in events), events[-3:]
    capture = validate_capture(run)
    assert any(call["outcome"] == "result" for call in capture["mcp_calls"]), capture
    assert not capture["unpaired_results"], capture
    assert not row["trace_is_error"] and not row["score_is_error"], row
    assert row["score"] == json.loads((run / "score.json").read_text())


CLAUDE_NONEXISTENT_MODEL = "bedrock/global.anthropic.claude-opus-5-5-nonexistent"


def test_claude_code_launch_of_a_nonexistent_model_records_the_provider_refusal(capture_row):
    """The Claude Code route refuses the id: the trial fails and no tool action runs.

    Claude Code records the provider's refusal as an agent message of its own,
    so the trace has an agent step that carries the error and no tool call.
    """
    if os.environ.get("TRACE_TESTBED_EXCEPTION_CONTROL") != "1" or not os.environ.get("TRACE_TESTBED_MCP_AGENT_MODEL"):
        pytest.skip("Set TRACE_TESTBED_EXCEPTION_CONTROL and TRACE_TESTBED_MCP_AGENT_MODEL for this live control")
    required = ("TRACE_TESTBED_EVIDENCE_DIR", "TRACE_TESTBED_LIVE_TIMEOUT_SECONDS", "RS_MCP_TASKS_PARENT",
                "RS_MCP_RUNS_ROOT", "RS_MCP_COST_LIMIT_USD", "AWS_BEARER_TOKEN_BEDROCK",
                "AWS_REGION", "AWS_DEFAULT_REGION")
    missing = [name for name in required if not os.environ.get(name)]
    assert not missing, f"The real exception control requires configuration: {missing}"

    import anyio
    from mcp import Client

    from mcp_adapter.recording import recorded_stdio
    from mcp_adapter.live_control_scenarios import scenario_failures

    base = Path(os.environ["TRACE_TESTBED_EVIDENCE_DIR"]).resolve()
    evidence = base.with_name(base.name + "-claude-invalid-model")
    evidence.mkdir(parents=True, exist_ok=False)
    model = CLAUDE_NONEXISTENT_MODEL if capture_row is None else capture_row["model"]
    task_id = "mcp-workspace-sum" if capture_row is None else capture_row["task_id"]
    run_id = "mcp-" + uuid4().hex if capture_row is None else capture_row["run_id"]
    row = {"observed_at": _now(), "run_id": run_id, "model": model,
           "task_id": task_id}
    destination = evidence / "invalid-model.json"
    _write(destination, row)

    async def exercise():
        with anyio.fail_after(float(os.environ["TRACE_TESTBED_LIVE_TIMEOUT_SECONDS"])):
            async with Client(recorded_stdio(PROJECT, evidence / "mcp-stdio.jsonl",
                                             evidence / "server.stderr.log",
                                             trial="claude-invalid-model"), cache=None) as client:
                launch = await client.call_tool("launch_task", {
                    "task_id": task_id, "model": model, "run_id": run_id, **capture_effort(capture_row)})
                row["launch_is_error"] = launch.is_error
                row["launch_task"] = launch.structured_content
                _write(destination, row)
                trace = await client.call_tool("get_trace", {"run_id": run_id})
                score = await client.call_tool("score_trace", {"run_id": run_id})
                row["get_trace_is_error"] = trace.is_error
                row["score_trace_is_error"] = score.is_error
                row["get_trace"] = trace.structured_content
                row["score_trace"] = score.structured_content
                _write(destination, row)

    asyncio.run(exercise())
    assert not row["launch_is_error"] and not row["get_trace_is_error"] and not row["score_trace_is_error"], row
    assert scenario_failures("unavailable-model", "claude-code", row["launch_task"],
                             row["get_trace"], row["score_trace"]) == []
    run = Path(os.environ["RS_MCP_RUNS_ROOT"]).resolve() / run_id
    assert row["score_trace"] == json.loads((run / "score.json").read_text())
