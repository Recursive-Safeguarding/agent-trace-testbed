"""Inspect scorer for a retained trajectory report."""

from inspect_ai.scorer import Score, Target, scorer
from inspect_ai.solver import TaskState

from mcp_adapter.trace_report import score_trace


@scorer(metrics=[])
def trace_report_scorer():
    async def score(state: TaskState, target: Target) -> Score:
        metadata = state.metadata or {}
        trajectory = metadata.get("trajectory")
        if not isinstance(trajectory, dict) or state.sample_id is None:
            raise ValueError("An Inspect sample needs an ATIF trajectory and sample ID")
        report = score_trace(
            trajectory, trace_id=str(state.sample_id),
            task_verifier=metadata.get("task_verifier"),
        )
        # The report has no numeric value: Inspect's metrics and epoch reducers skip it.
        return Score.unscored(metadata=report.model_dump(mode="json"))

    return score
