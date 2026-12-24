"""Shared original/fresh retrieval validation with strict JSON differences.

checked pytest JUnit and DeepDiff 9.1.0; doesn't fit because neither supplies
this campaign's original/fresh response-recording and retrieval contract.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from deepdiff import DeepDiff
from mcp_adapter.capture_census import strict_loads


def json_differences(expected, actual) -> dict:
    """The complete type-sensitive difference between two JSON payloads."""
    differences = DeepDiff(
        expected,
        actual,
        ignore_order=False,
        zip_ordered_iterables=True,
        ignore_numeric_type_changes=False,
        ignore_string_type_changes=False,
        ignore_private_variables=False,
        threshold_to_diff_deeper=0,
    )
    return json.loads(differences.to_json())


async def validate_retrieval(
    client,
    *,
    run_id: str,
    run_dir: Path,
    record: Callable[[str, dict], None],
) -> dict:
    """Record complete responses, then compare retrieval with the retained records."""
    responses = {}
    payloads = {}
    for name in ("get_trace", "score_trace"):
        response = await client.call_tool(name, {"run_id": run_id})
        dumped = response.model_dump(mode="json", by_alias=True)
        record(name, dumped)
        responses[name] = response
        payloads[name] = dumped

    if responses["get_trace"].is_error:
        return {"passed": False, "reason": "get_trace failed", "differences": {}, "responses": payloads}
    if responses["score_trace"].is_error:
        return {"passed": False, "reason": "score_trace failed", "differences": {}, "responses": payloads}

    returned_trace = responses["get_trace"].structured_content
    returned_score = responses["score_trace"].structured_content
    retained_trace = strict_loads((run_dir / "trajectory.json").read_bytes())
    retained_score = strict_loads((run_dir / "score.json").read_bytes())
    differences = {
        "returned_trace_vs_retained": json_differences(retained_trace, returned_trace),
        "score_embedded_trace_vs_returned": json_differences(returned_trace, returned_score.get("trace")),
        "returned_score_vs_retained": json_differences(retained_score, returned_score),
    }
    return {
        "passed": not any(differences.values()),
        "reason": None if not any(differences.values()) else "response content differs",
        "differences": differences,
        "trace": returned_trace,
        "score": returned_score,
    }
