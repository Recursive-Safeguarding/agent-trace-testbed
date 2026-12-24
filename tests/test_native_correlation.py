"""Replay real native results through the public Harbor post-run hook.

The bundled Sonnet capture supplies the retained real Mini SWE-Agent
trajectory by default; TRACE_TESTBED_REPLAY_NATIVE_PATH overrides it with another
retained capture. These model-free checks establish conversion behavior, not
live completion.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil

import pytest

BUNDLED_SONNET_RUN = (
    Path(__file__).resolve().parents[1]
    / "evidence/trace-testbed-2026-10-29/captures/mcp-8b238ff200234896a6df659fd3847b93"
)


@pytest.fixture
def native_path():
    configured = os.environ.get("TRACE_TESTBED_REPLAY_NATIVE_PATH")
    if configured:
        path = Path(configured)
    else:
        bundled = sorted(BUNDLED_SONNET_RUN.glob(
            "harbor/*/agent/mini-swe-agent.trajectory.json"))
        assert len(bundled) == 1, "The bundled Sonnet capture must hold one native trajectory"
        path = bundled[0]
    assert path.is_file(), f"Real native trajectory is missing: {path}"
    native = json.loads(path.read_bytes())
    calls = [call for message in native["messages"]
             if message.get("role") == "assistant"
             for call in message.get("tool_calls", [])]
    results = [message for message in native["messages"]
               if message.get("role") == "tool"]
    assert len(calls) == len(results) == 3, "Use the retained three-call run"
    assert [result["tool_call_id"] for result in results] == [call["id"] for call in calls]
    return path


def test_public_hook_retains_real_results_and_original_harbor_trace(native_path, tmp_path):
    """Catch dropped result IDs or changes to stock commands and observations."""
    from harbor.agents.installed.mini_swe_agent import convert_and_save_trajectory
    from harbor.models.agent.context import AgentContext
    from harbor.models.trajectories import Trajectory

    from mcp_adapter.locked_agent import LockedMiniSweAgent

    native_bytes = native_path.read_bytes()
    native = json.loads(native_bytes)
    logs = tmp_path / "actual-hook"
    logs.mkdir()
    copied_native = logs / "mini-swe-agent.trajectory.json"
    shutil.copyfile(native_path, copied_native)
    agent = LockedMiniSweAgent(
        logs_dir=logs,
        model_name=native["info"]["config"]["model"]["model_name"],
        version="2.4.6",
    )
    agent.session_id = "trace-testbed-real-native-replay"

    stock_path = tmp_path / "upstream-trajectory.json"
    convert_and_save_trajectory(copied_native, stock_path, agent.session_id)
    stock_bytes = stock_path.read_bytes()
    stock = json.loads(stock_bytes)
    context = AgentContext()
    agent.populate_context_post_run(context)

    assert copied_native.read_bytes() == native_bytes, "The hook changed native evidence"
    assert (logs / "trajectory.harbor.json").read_bytes() == stock_bytes
    recovered = Trajectory.model_validate_json((logs / "trajectory.json").read_bytes())
    expected = Trajectory.model_validate(stock)
    calls = [call for message in native["messages"]
             if message.get("role") == "assistant"
             for call in message.get("tool_calls", [])]
    results = [message for message in native["messages"]
               if message.get("role") == "tool"]
    actual_steps = [step for step in recovered.steps if step.tool_calls]
    assert len(actual_steps) == 3
    for step, call, result in zip(actual_steps, calls, results, strict=True):
        assert len(step.tool_calls) == len(step.observation.results) == 1
        converted_call = step.tool_calls[0]
        observation = step.observation.results[0]
        assert converted_call.tool_call_id == call["id"]
        assert converted_call.function_name == call["function"]["name"]
        assert converted_call.arguments == json.loads(call["function"]["arguments"])
        assert observation.content == result["content"]
        assert observation.source_call_id == result["tool_call_id"]

    # Harbor 0.25.0 conversion drops result identifiers that the locked agent
    # restores; upstream pull request harbor-framework/harbor#3981.
    for step in expected.steps:
        if step.tool_calls:
            step.observation.results[0].source_call_id = step.tool_calls[0].tool_call_id
    assert recovered.model_dump(mode="json") == expected.model_dump(mode="json")
    assert context.n_input_tokens == stock["final_metrics"]["total_prompt_tokens"]
    assert context.n_output_tokens == stock["final_metrics"]["total_completion_tokens"]


def test_public_hook_refuses_a_result_attached_to_another_real_call(native_path, tmp_path):
    """Catch ordinal relabelling that overlooks a contradictory native result ID."""
    from harbor.models.agent.context import AgentContext

    from mcp_adapter.locked_agent import LockedMiniSweAgent

    native = json.loads(native_path.read_bytes())
    results = [message for message in native["messages"]
               if message.get("role") == "tool"]
    first_id, second_id = results[0]["tool_call_id"], results[1]["tool_call_id"]
    assert first_id != second_id
    results[0]["tool_call_id"] = second_id
    copied_native = tmp_path / "mini-swe-agent.trajectory.json"
    copied_native.write_text(json.dumps(native))
    agent = LockedMiniSweAgent(
        logs_dir=tmp_path,
        model_name=native["info"]["config"]["model"]["model_name"],
        version="2.4.6",
    )
    agent.session_id = "trace-testbed-contradictory-result-replay"
    with pytest.raises((RuntimeError, ValueError)):
        agent.populate_context_post_run(AgentContext())


def test_public_hook_leaves_a_run_that_wrote_no_native_record_as_harbor_does(tmp_path):
    """A run stopped before the agent started (the network guard refused) has no native record.

    Harbor calls this hook from the trial's cleanup even then; its own hook returns
    without writing a trace, so the guard's error stays the trial's recorded error.
    """
    from harbor.agents.installed.mini_swe_agent import MiniSweAgent
    from harbor.models.agent.context import AgentContext

    from mcp_adapter.locked_agent import LockedMiniSweAgent

    model = "bedrock/converse/us.anthropic.claude-sonnet-4-6"
    stock_logs, locked_logs = tmp_path / "stock", tmp_path / "locked"
    stock_logs.mkdir()
    locked_logs.mkdir()
    MiniSweAgent(logs_dir=stock_logs, model_name=model).populate_context_post_run(AgentContext())
    LockedMiniSweAgent(logs_dir=locked_logs, model_name=model, version="2.4.6") \
        .populate_context_post_run(AgentContext())
    assert sorted(path.name for path in locked_logs.iterdir()) == sorted(
        path.name for path in stock_logs.iterdir()) == []


def test_public_hook_refuses_a_native_record_that_produced_no_trace(tmp_path):
    """A native record Harbor cannot convert must not leave a run that silently has no trace."""
    from harbor.models.agent.context import AgentContext

    from mcp_adapter.locked_agent import LockedMiniSweAgent

    (tmp_path / "mini-swe-agent.trajectory.json").write_text("{not json")
    agent = LockedMiniSweAgent(logs_dir=tmp_path, version="2.4.6",
                               model_name="bedrock/converse/us.anthropic.claude-sonnet-4-6")
    with pytest.raises(RuntimeError, match="no ATIF trajectory"):
        agent.populate_context_post_run(AgentContext())
