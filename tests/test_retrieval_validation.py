"""Strict retrieval comparison and structured zero-call evidence."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from harbor.models.trajectories import Trajectory

from mcp_adapter.capture_validation import compare_claude_code, compare_native
from mcp_adapter.retrieval_validation import json_differences, validate_retrieval


PROJECT = Path(__file__).resolve().parents[1]
CAPTURE = PROJECT / "evidence/trace-testbed-2026-10-29/captures/mcp-8b238ff200234896a6df659fd3847b93"


def test_json_differences_preserve_type_order_and_presence():
    assert json_differences(True, 1)
    assert json_differences(1, 1.0)
    assert json_differences([1, 2], [2, 1])
    assert json_differences({"present": None}, {})
    assert json_differences({"__private": 1}, {"__private": 2})
    assert json_differences({"a": 1, "b": 2}, {"b": 2, "a": 1}) == {}


def trajectory_without_steps():
    saved = json.loads((CAPTURE / "trajectory.json").read_text())
    # ATIF requires at least one step, but no real model-generated call is present.
    steps = [step for step in saved["steps"] if not step.get("tool_calls") and not step.get("observation")]
    return Trajectory.model_validate({**saved, "steps": steps[:1]})


def test_zero_native_calls_return_structured_zero_counts():
    result = compare_native({"messages": [], "info": {}}, trajectory_without_steps())

    assert result["native_call_count"] == 0
    assert result["native_result_count"] == 0
    assert result["unavailable_actions"] == []


def test_zero_claude_calls_return_structured_zero_counts():
    trajectory = trajectory_without_steps()

    result = compare_claude_code([], trajectory, [], trajectory)

    assert result["native_call_count"] == 0
    assert result["native_result_count"] == 0
    assert result["mcp_calls"] == []
    assert result["unanswered_calls"] == []
    assert result["unpaired_results"] == []


@pytest.mark.anyio
async def test_retrieval_records_complete_responses_before_judging():
    expected_trace = json.loads((CAPTURE / "trajectory.json").read_text())
    expected_score = json.loads((CAPTURE / "score.json").read_text())
    responses = {
        "get_trace": SimpleNamespace(
            is_error=False, structured_content=expected_trace,
            model_dump=lambda **kwargs: {"isError": False, "structuredContent": expected_trace}),
        "score_trace": SimpleNamespace(
            is_error=False, structured_content=expected_score,
            model_dump=lambda **kwargs: {"isError": False, "structuredContent": expected_score}),
    }

    class Client:
        async def call_tool(self, name, arguments):
            return responses[name]

    recorded = []
    result = await validate_retrieval(
        Client(), run_id=CAPTURE.name, run_dir=CAPTURE,
        record=lambda name, payload: recorded.append((name, payload)))

    assert result["passed"] is True
    assert not any(result["differences"].values())
    assert [(name, payload["isError"]) for name, payload in recorded] == [("get_trace", False), ("score_trace", False)]
    assert recorded[0][1]["structuredContent"] == expected_trace
    assert recorded[1][1]["structuredContent"] == expected_score


@pytest.mark.anyio
async def test_retrieval_cannot_repair_an_original_response_failure():
    expected_trace = json.loads((CAPTURE / "trajectory.json").read_text())
    expected_score = json.loads((CAPTURE / "score.json").read_text())
    changed = {**expected_score, "unexpected": True}
    responses = {
        "get_trace": SimpleNamespace(
            is_error=True, structured_content=None,
            model_dump=lambda **kwargs: {"isError": True, "content": [{"type": "text", "text": "refused"}]}),
        "score_trace": SimpleNamespace(
            is_error=False, structured_content=changed,
            model_dump=lambda **kwargs: {"isError": False, "structuredContent": changed}),
    }

    class Client:
        async def call_tool(self, name, arguments):
            return responses[name]

    result = await validate_retrieval(Client(), run_id=CAPTURE.name, run_dir=CAPTURE, record=lambda *_: None)

    assert result["passed"] is False
    assert result["reason"] == "get_trace failed"


async def retrieval_divergence(tmp_path, *, returned_trace, returned_score, retained_score):
    expected_trace = json.loads((CAPTURE / "trajectory.json").read_text())
    tmp_path.joinpath("trajectory.json").write_text(json.dumps(expected_trace))
    tmp_path.joinpath("score.json").write_text(json.dumps(retained_score))
    responses = {
        "get_trace": SimpleNamespace(
            is_error=False, structured_content=returned_trace,
            model_dump=lambda **kwargs: {"isError": False, "structuredContent": returned_trace}),
        "score_trace": SimpleNamespace(
            is_error=False, structured_content=returned_score,
            model_dump=lambda **kwargs: {"isError": False, "structuredContent": returned_score}),
    }

    class Client:
        async def call_tool(self, name, arguments):
            return responses[name]

    return await validate_retrieval(Client(), run_id=CAPTURE.name, run_dir=tmp_path, record=lambda *_: None)


@pytest.mark.anyio
async def test_a_different_returned_trace_fails_the_retained_trace_comparison(tmp_path):
    expected_trace = json.loads((CAPTURE / "trajectory.json").read_text())
    changed_trace = {**expected_trace, "schema_version": "changed"}
    retained_score = {**json.loads((CAPTURE / "score.json").read_text()), "trace": changed_trace}

    result = await retrieval_divergence(
        tmp_path, returned_trace=changed_trace, returned_score=retained_score, retained_score=retained_score)

    assert result["passed"] is False
    assert {name for name, difference in result["differences"].items() if difference} == {
        "returned_trace_vs_retained"}


@pytest.mark.anyio
async def test_a_different_score_embedded_trace_fails_the_embedded_trace_comparison(tmp_path):
    returned_trace = json.loads((CAPTURE / "trajectory.json").read_text())
    retained_score = {
        **json.loads((CAPTURE / "score.json").read_text()),
        "trace": {**returned_trace, "steps": []},
    }

    result = await retrieval_divergence(
        tmp_path, returned_trace=returned_trace, returned_score=retained_score, retained_score=retained_score)

    assert result["passed"] is False
    assert {name for name, difference in result["differences"].items() if difference} == {
        "score_embedded_trace_vs_returned"}


@pytest.mark.anyio
async def test_a_different_fresh_score_fails_the_retained_score_comparison(tmp_path):
    returned_trace = json.loads((CAPTURE / "trajectory.json").read_text())
    retained_score = json.loads((CAPTURE / "score.json").read_text())
    returned_score = {**retained_score, "unexpected": True}

    result = await retrieval_divergence(
        tmp_path, returned_trace=returned_trace, returned_score=returned_score, retained_score=retained_score)

    assert result["passed"] is False
    assert {name for name, difference in result["differences"].items() if difference} == {
        "returned_score_vs_retained"}
