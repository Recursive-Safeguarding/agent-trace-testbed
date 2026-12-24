"""A command that exits nonzero keeps its result, exit status included, in the converted trace.

The locked Mini SWE-Agent converts the agent's native record into the ATIF
trace that `get_trace` serves. README.md and RESULTS.md state that the
conversion retains each call's result, with the result identifiers and
contents of the native record, in order; a failing command is no exception.
"""

from __future__ import annotations

import json

MODEL = "bedrock/converse/qwen.qwen3-coder-next"
# The retained native record's format for a command that exited 1.
FAILING_RESULT = json.dumps({
    "returncode": 1,
    "output": (
        "Traceback (most recent call last):\n"
        '  File "/work/run.py", line 1, in <module>\n'
        "    import nonexistent_module\n"
        "ModuleNotFoundError: No module named 'nonexistent_module'\n"
    ),
}, indent=2)
PASSING_RESULT = json.dumps({"returncode": 0, "output": "OK\n"}, indent=2)


def bash_call(call_id: str, command: str) -> dict:
    return {
        "role": "assistant",
        "content": "Running a command.",
        "tool_calls": [{
            "index": 1, "id": call_id, "type": "function",
            "function": {"name": "bash", "arguments": json.dumps({"command": command})},
        }],
    }


def test_a_nonzero_exit_result_stays_with_its_call_in_the_converted_trace(tmp_path):
    from harbor.models.agent.context import AgentContext
    from harbor.models.trajectories import Trajectory

    from mcp_adapter.locked_agent import LockedMiniSweAgent

    native = {
        "info": {"mini_version": "2.4.6", "config": {"model": {"model_name": MODEL}}},
        "trajectory_format": "mini-swe-agent-1.1",
        "messages": [
            {"role": "system", "content": "You can interact with a computer."},
            {"role": "user", "content": "Repair /work/run.py so that it prints OK."},
            bash_call("call-run", "cd /work && python run.py 2>&1"),
            {"role": "tool", "tool_call_id": "call-run", "content": FAILING_RESULT},
            bash_call("call-rerun", "cd /work && python run.py"),
            {"role": "tool", "tool_call_id": "call-rerun", "content": PASSING_RESULT},
        ],
    }
    (tmp_path / "mini-swe-agent.trajectory.json").write_text(json.dumps(native))
    agent = LockedMiniSweAgent(logs_dir=tmp_path, model_name=MODEL, version="2.4.6")
    agent.session_id = "nonzero-exit"

    agent.populate_context_post_run(AgentContext())

    trace = Trajectory.model_validate_json((tmp_path / "trajectory.json").read_bytes())
    results = [
        (step.tool_calls[0].tool_call_id, result.source_call_id, result.content)
        for step in trace.steps if step.tool_calls
        for result in step.observation.results
    ]
    assert results == [
        ("call-run", "call-run", FAILING_RESULT),
        ("call-rerun", "call-rerun", PASSING_RESULT),
    ]
