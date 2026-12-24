"""Reports of retained Harbor trajectories and verifier results."""

from __future__ import annotations

from typing import Any

from harbor.models.trajectories import Trajectory
from pydantic import BaseModel


class TraceReport(BaseModel):
    trace_id: str
    trace: Trajectory
    task_verifier: dict[str, Any] | None
    missing_evidence: dict[str, str]


def score_trace(
    trace: Trajectory | dict[str, Any], *, trace_id: str,
    task_verifier: dict[str, Any] | None,
) -> TraceReport:
    return TraceReport(
        trace_id=trace_id,
        trace=trace,
        task_verifier=task_verifier,
        missing_evidence=(
            {"task_verifier": "No task verifier result was supplied."}
            if task_verifier is None else {}
        ),
    )
