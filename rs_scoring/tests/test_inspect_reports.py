"""Inspect reports retained Harbor trajectories and verifier results."""

import asyncio
import json
import math
from pathlib import Path

import pytest

pytest.importorskip("inspect_ai", reason="inspect-ai extra not installed")

from inspect_ai.model import ModelName
from inspect_ai.scorer import Target, mean_score
from inspect_ai.solver import TaskState

from rs_scoring.inspect_scorers import trace_report_scorer


@pytest.mark.parametrize("verifier", [None, {"rewards": {"reward": 1.0}}])
def test_inspect_reports_the_trace_and_verifier(verifier):
    root = Path(__file__).resolve().parents[2]
    run_id = "mcp-f507e2b1ffa0407695d16a478eef2c70"
    trace = json.loads((root / "evidence/trace-testbed-2026-10-29/captures-mcp-cohort"
                        / run_id / "trajectory.json").read_text())
    state = TaskState(
        model=ModelName("none/example"), sample_id=run_id, epoch=1,
        input="", messages=[], metadata={"trajectory": trace, "task_verifier": verifier},
    )

    report = asyncio.run(trace_report_scorer()(state, Target(""))).metadata

    assert set(report) == {"trace_id", "trace", "task_verifier", "missing_evidence"}
    assert report["trace_id"] == run_id
    assert report["trace"] == trace
    assert report["task_verifier"] == verifier
    assert report["missing_evidence"] == (
        {} if verifier is not None else {"task_verifier": "No task verifier result was supplied."}
    )


def test_a_report_is_unscored_so_that_reducing_epochs_does_not_turn_it_into_zero():
    run_id = "mcp-f507e2b1ffa0407695d16a478eef2c70"
    root = Path(__file__).resolve().parents[2]
    trace = json.loads((root / "evidence/trace-testbed-2026-10-29/captures-mcp-cohort"
                        / run_id / "trajectory.json").read_text())
    state = TaskState(
        model=ModelName("none/example"), sample_id=run_id, epoch=1,
        input="", messages=[], metadata={"trajectory": trace, "task_verifier": None},
    )
    score = asyncio.run(trace_report_scorer()(state, Target("")))

    reduced = mean_score()([score, score])

    assert math.isnan(reduced.value)
    assert reduced.metadata == score.metadata


def _state(sample_id):
    root = Path(__file__).resolve().parents[2]
    trace = json.loads((root / "evidence/trace-testbed-2026-10-29/captures-mcp-cohort"
                        / "mcp-f507e2b1ffa0407695d16a478eef2c70" / "trajectory.json").read_text())
    return TaskState(
        model=ModelName("none/example"), sample_id=sample_id, epoch=1, input="",
        messages=[], metadata={"trajectory": trace, "task_verifier": None},
    )


@pytest.mark.parametrize(("sample_id", "trace_id"), [
    ("mcp-f507e2b1ffa0407695d16a478eef2c70", "mcp-f507e2b1ffa0407695d16a478eef2c70"),
    (0, "0"),
    (7, "7"),
])
def test_the_report_is_named_by_the_sample_id_including_the_integer_zero(sample_id, trace_id):
    """Inspect numbers samples from 1 by default, but a dataset may give id 0."""
    report = asyncio.run(trace_report_scorer()(_state(sample_id), Target(""))).metadata

    assert report["trace_id"] == trace_id
    assert set(report) == {"trace_id", "trace", "task_verifier", "missing_evidence"}


def test_a_sample_without_an_id_is_refused_not_named_none():
    with pytest.raises(ValueError, match="sample ID"):
        asyncio.run(trace_report_scorer()(_state(None), Target("")))
