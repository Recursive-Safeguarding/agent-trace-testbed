"""Exercise offline validation on a retained model-backed capture."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
from harbor.models.trajectories import Trajectory

from mcp_adapter.capture_validation import compare_native


PROJECT = Path(__file__).resolve().parents[1]
CAPTURE = PROJECT / "evidence/trace-testbed-2026-10-29/captures/mcp-8b238ff200234896a6df659fd3847b93"
CLI = PROJECT / "scripts/validate_trace_capture.py"


def validate(capture, *, optimized=False):
    return subprocess.run(
        [sys.executable, *(["-O"] if optimized else []), str(CLI), str(capture)],
        cwd=PROJECT, capture_output=True, text=True, check=False,
    )


def test_retained_sonnet_capture_reports_actual_call_and_result_parity():
    before = {path: hashlib.sha256(path.read_bytes()).hexdigest()
              for path in CAPTURE.rglob("*") if path.is_file()}
    completed = validate(CAPTURE)
    assert completed.returncode == 0, completed.stderr
    report = json.loads(completed.stdout)
    assert report["atif_valid"] is True
    assert report["native_parity"] is True
    assert report["steps"] == 5
    assert report["native_call_count"] == 3
    assert report["native_result_count"] == 3
    assert before == {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in before}


@pytest.mark.parametrize("optimized", [False, True])
@pytest.mark.parametrize("changed", ["arguments", "result"])
def test_changed_native_capture_is_rejected(tmp_path, changed, optimized):
    capture = shutil.copytree(CAPTURE, tmp_path / "capture")
    native_path, = capture.glob("harbor/*/agent/mini-swe-agent.trajectory.json")
    native = json.loads(native_path.read_text())
    if changed == "arguments":
        message = next(row for row in native["messages"] if row.get("tool_calls"))
        message["tool_calls"][0]["function"]["arguments"] = '{"command":"printf changed"}'
    else:
        message = next(row for row in native["messages"] if row.get("role") == "tool")
        message["content"] = "changed native result"
    native_path.write_text(json.dumps(native))
    completed = validate(capture, optimized=optimized)
    assert completed.returncode != 0
    assert "ATIF changed" in completed.stderr
    assert not completed.stdout


def test_invalid_atif_is_rejected_before_reporting_success(tmp_path):
    capture = shutil.copytree(CAPTURE, tmp_path / "capture")
    path = capture / "trajectory.json"
    trace = json.loads(path.read_text())
    trace["steps"][0]["source"] = "invalid-source"
    path.write_text(json.dumps(trace))
    completed = validate(capture)
    assert completed.returncode != 0
    assert "source" in completed.stderr
    assert not completed.stdout


def test_a_mini_result_moved_away_from_its_call_is_rejected():
    native_path, = CAPTURE.glob("harbor/*/agent/mini-swe-agent.trajectory.json")
    native = json.loads(native_path.read_text())
    trace = Trajectory.model_validate_json((CAPTURE / "trajectory.json").read_bytes())
    result_steps = [step for step in trace.steps if step.observation and step.observation.results]
    moved = result_steps[0].observation.results.pop(0)
    result_steps[1].observation.results.insert(0, moved)

    with pytest.raises(ValueError, match="away from its call"):
        compare_native(native, trace)


CLAUDE_CAPTURE = next(iter(sorted(
    (PROJECT / "evidence/trace-testbed-2026-10-29/captures-mcp-cohort").glob("mcp-*"))))


@pytest.mark.parametrize("optimized", [False, True])
def test_changed_claude_mcp_result_is_rejected_by_the_shipped_cli(tmp_path, optimized):
    capture = shutil.copytree(CLAUDE_CAPTURE, tmp_path / "claude-capture")
    trace_path = capture / "trajectory.json"
    trace = json.loads(trace_path.read_text())
    step = next(step for step in trace["steps"] if any(
        call["function_name"].startswith("mcp__")
        for call in step.get("tool_calls") or []))
    step["observation"]["results"][0]["content"] = "a substituted MCP result"
    trace_path.write_text(json.dumps(trace))

    completed = validate(capture, optimized=optimized)

    assert completed.returncode != 0, completed.stdout
    assert "native result" in completed.stderr
    assert not completed.stdout


@pytest.mark.parametrize("optimized", [False, True])
def test_reordered_claude_calls_are_rejected_by_the_shipped_cli(tmp_path, optimized):
    capture = shutil.copytree(CLAUDE_CAPTURE, tmp_path / "claude-capture")
    trace_path = capture / "trajectory.json"
    trace = json.loads(trace_path.read_text())
    positions = [i for i, step in enumerate(trace["steps"]) if any(
        call["function_name"].startswith("mcp__")
        for call in step.get("tool_calls") or [])]
    first, second = positions[:2]
    # Keep each result with its own call and keep schema-valid step numbers.
    # The only corruption is the order of two real captured actions.
    trace["steps"][first], trace["steps"][second] = (
        trace["steps"][second], trace["steps"][first])
    for index, step in enumerate(trace["steps"], 1):
        step["step_id"] = index
    trace_path.write_text(json.dumps(trace))

    completed = validate(capture, optimized=optimized)

    assert completed.returncode != 0, completed.stdout
    assert "order" in completed.stderr
    assert not completed.stdout


FEEDBACK_CAPTURE = PROJECT / "evidence/trace-testbed-2026-10-29/captures/mcp-51097aa9b23b47049f3f23e335d47cf7"


def feedback_inputs() -> tuple[dict, Trajectory, list[int]]:
    """The retained native record, its ATIF trace and the positions of the native
    user messages that are not the task prompt (the model's tool-call errors)."""
    native_path, = FEEDBACK_CAPTURE.glob("harbor/*/agent/mini-swe-agent.trajectory.json")
    native = json.loads(native_path.read_text())
    trace = Trajectory.model_validate_json((FEEDBACK_CAPTURE / "trajectory.json").read_bytes())
    feedback = [index for index, message in enumerate(native["messages"])
                if message.get("role") == "user" and index > 1]
    return native, trace, feedback


def test_the_retained_native_feedback_matches_the_atif_trace():
    """The control for the cases below: the unchanged record is accepted and holds two feedback messages."""
    native, trace, feedback = feedback_inputs()
    assert len(feedback) == 2
    assert compare_native(native, trace)["unlinked_feedback_count"] == 2


@pytest.mark.parametrize("change", ["appended", "changed", "swapped"])
def test_native_feedback_the_atif_trace_does_not_match_is_refused(change):
    """mcp_adapter/README.md, Capture validation: native user feedback stays in the trace, unchanged."""
    native, trace, (first, second) = feedback_inputs()
    messages = native["messages"]
    if change == "appended":
        messages.append({"role": "user", "content": "An instruction the trace never recorded."})
    elif change == "changed":
        messages[first]["content"] += "\nAn added sentence."
    else:
        messages[first]["content"], messages[second]["content"] = (
            messages[second]["content"], messages[first]["content"])

    with pytest.raises(ValueError, match="feedback"):
        compare_native(native, trace)


def test_a_numeric_argument_the_atif_holds_as_a_boolean_is_refused_for_mini():
    """The native arguments carry 1; the trace carries true. Python's == treats them as equal."""
    native_path, = CAPTURE.glob("harbor/*/agent/mini-swe-agent.trajectory.json")
    native = json.loads(native_path.read_text())
    message = next(row for row in native["messages"] if row.get("tool_calls"))
    arguments = json.loads(message["tool_calls"][0]["function"]["arguments"])
    arguments["timeout"] = 1
    message["tool_calls"][0]["function"]["arguments"] = json.dumps(arguments)
    trace = Trajectory.model_validate_json((CAPTURE / "trajectory.json").read_bytes())
    call = next(call for step in trace.steps for call in step.tool_calls or [])
    call.arguments = {**call.arguments, "timeout": True}

    with pytest.raises(ValueError, match="native calls"):
        compare_native(native, trace)
