"""A command that acts and then submits is recorded as executed.

mini-swe-agent raises ``Submitted`` from inside ``execute()`` after the command
has completed with returncode 0, so a command such as
``touch effect-exists; echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT`` has run, and
had its effect, when the submission arrives. The upstream formatter pads a
missing result with an ``action was not executed`` placeholder, which would
claim a nonexecution.

These tests pin the contract:

- the terminal action is recorded with the result the submission path carries;
- the submission event stays a separate event;
- a result that is genuinely missing is recorded as unavailable, never as a
  nonexecution, and the validator does not infer nonexecution from the
  upstream placeholder.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from mcp_adapter.locked_agent import LockedMiniSweAgent
from tests.test_durable_capture import make_agent, selected_agent_class

REPO = Path(__file__).resolve().parents[1]
SUBMISSION_TEXT = "the-final-answer-is-4"


def run_submitting_agent(tmp_path: Path) -> tuple[dict, Path]:
    """Run one command that both acts and submits; return the native record."""
    work = tmp_path / "work"
    work.mkdir()
    marker = work / "effect-exists"
    output_path = tmp_path / "native" / "mini-swe-agent.trajectory.json"
    output_path.parent.mkdir()
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps({
        "task": "Create the effect and submit.",
        "submit_command": (f"touch {marker}; echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT; "
                           f"echo {SUBMISSION_TEXT}"),
        "cwd": str(work),
        "output_path": str(output_path),
        "agent_class": selected_agent_class(make_agent(tmp_path)),
    }))
    runner = subprocess.run(
        [sys.executable, str(REPO / "tests" / "durable_agent_runner.py"), str(spec_path)],
        cwd=REPO, env={**os.environ, "PYTHONPATH": str(REPO)},
        capture_output=True, text=True, timeout=300,
    )
    assert runner.returncode == 0, runner.stderr
    assert marker.exists(), "the submitted command ran"
    return json.loads(output_path.read_text()), marker


def native_results(native: dict) -> list[tuple[str, dict]]:
    results = []
    for message in native["messages"]:
        if message.get("role") == "tool":
            results.append((message["tool_call_id"], json.loads(message["content"])))
    return results


def test_the_submitted_command_is_recorded_as_executed(tmp_path):
    """The command that submitted ran, and the record says so."""
    native, _marker = run_submitting_agent(tmp_path)
    calls = [call["id"] for message in native["messages"]
             if message.get("role") == "assistant"
             for call in message.get("tool_calls") or []]
    assert calls == ["offline-call-1"]
    results = native_results(native)
    assert len(results) == 1, "the executed command keeps its result"
    call_id, result = results[0]
    assert call_id == "offline-call-1"
    assert result.get("exception_info") != "action was not executed", (
        "a command that ran may not be recorded as one that did not execute"
    )
    assert result.get("returncode") == 0, result
    assert result.get("output") == f"{SUBMISSION_TEXT}\n", result
    # The submission event stays separate from the command's observation.
    exits = [message for message in native["messages"] if message.get("role") == "exit"]
    assert len(exits) == 1, exits
    assert exits[0].get("extra", {}).get("exit_status") == "Submitted", exits[0]


def validated_report(tmp_path: Path, native: dict) -> dict:
    """The offline validator's report for a native record, through the ATIF
    conversion and the production post-run hook."""
    from harbor.agents.installed.mini_swe_agent import convert_and_save_trajectory
    from harbor.models.agent.context import AgentContext

    from mcp_adapter.capture_validation import validate_capture

    logs = tmp_path / "hook-logs"
    logs.mkdir()
    copied_native = logs / "mini-swe-agent.trajectory.json"
    copied_native.write_text(json.dumps(native))
    stock = logs / "stock-trajectory.json"
    convert_and_save_trajectory(copied_native, stock, "trace-testbed-submitted-replay")
    agent = LockedMiniSweAgent(
        logs_dir=logs, model_name="bedrock/converse/anthropic.claude-sonnet-4-6",
        version="2.4.6",
    )
    agent.session_id = "trace-testbed-submitted-replay"
    (logs / "trajectory.json").write_bytes(stock.read_bytes())
    agent.populate_context_post_run(AgentContext())

    capture = tmp_path / "capture"
    (capture / "harbor" / "trial" / "agent").mkdir(parents=True)
    (capture / "trajectory.json").write_bytes((logs / "trajectory.json").read_bytes())
    shutil.copyfile(
        copied_native,
        capture / "harbor" / "trial" / "agent" / "mini-swe-agent.trajectory.json",
    )
    return validate_capture(capture)


def test_the_capture_validator_does_not_call_the_submission_a_nonexecution(tmp_path):
    """The validator reports an unestablished result, not a nonexecution."""
    native, _marker = run_submitting_agent(tmp_path)
    report = validated_report(tmp_path, native)
    assert report["native_call_count"] == 1
    assert report["native_result_count"] == 1
    assert report["unavailable_actions"] == [], (
        "the command's result was recorded, so nothing is unavailable"
    )


def test_the_validator_reports_the_upstream_placeholder_as_unavailable_not_as_nonexecution(
    tmp_path,
):
    """Positive control for the assertion above, on the report's real key.

    The report names the calls whose result does not establish execution
    under ``unavailable_actions``. A native record that still carries the
    upstream formatter's "action was not executed" placeholder must show up
    there, and the validator must not describe it as a nonexecution; without
    this case the empty-list assertion above could not fail.
    """
    native, _marker = run_submitting_agent(tmp_path)
    (tool_message,) = [message for message in native["messages"]
                       if message.get("role") == "tool"]
    tool_message["content"] = json.dumps({
        "returncode": -1, "output": "", "exception_info": "action was not executed"})
    report = validated_report(tmp_path, native)
    unavailable = report["unavailable_actions"]
    assert [entry["call_id"] for entry in unavailable] == ["offline-call-1"], report
    assert "does not establish execution" in unavailable[0]["reason"], unavailable
    assert not any("nonexecut" in key for key in report), sorted(report)


def test_a_recorded_observation_keeps_its_bytes_in_every_later_checkpoint(tmp_path):
    """A completed command's observation, its timestamp included, is the same
    in the checkpoint written when it returned and in the final record.

    The upstream formatter stamps every observation with the time it formats
    it. Two commands run in one message; the second copies the checkpoint that
    exists while it runs, which holds the first command's observation.
    """
    work = tmp_path / "work"
    work.mkdir()
    output_path = tmp_path / "native" / "mini-swe-agent.trajectory.json"
    output_path.parent.mkdir()
    during = work / "checkpoint-while-the-second-command-runs.json"
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps({
        "task": "Run two commands in one message.",
        "single_message": True,
        "first_command": "printf first-output",
        "second_command": f"sleep 0.2 && cp {output_path} {during}",
        "cwd": str(work),
        "output_path": str(output_path),
        "agent_class": selected_agent_class(make_agent(tmp_path)),
        "step_limit": 1,
    }))
    runner = subprocess.run(
        [sys.executable, str(REPO / "tests" / "durable_agent_runner.py"), str(spec_path)],
        cwd=REPO, env={**os.environ, "PYTHONPATH": str(REPO)},
        capture_output=True, text=True, timeout=300,
    )
    assert runner.returncode == 0, runner.stderr

    def first_observation(record: dict) -> dict:
        (observation,) = [message for message in record["messages"]
                          if message.get("tool_call_id") == "offline-call-1"]
        return observation

    checkpoint = first_observation(json.loads(during.read_text()))
    assert "first-output" in checkpoint["content"], checkpoint
    assert first_observation(json.loads(output_path.read_text())) == checkpoint
