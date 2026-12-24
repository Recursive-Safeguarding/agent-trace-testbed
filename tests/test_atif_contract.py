"""Public ATIF ingestion and scoring contracts."""

import json
from pathlib import Path
import shutil

from mcp.server.mcpserver.exceptions import ToolError
import pytest

from mcp_adapter.runtime import Runtime


def test_retained_run_scoring_does_not_require_the_current_task_catalogue(tmp_path):
    project = Path(__file__).resolve().parents[1]
    run_id = "mcp-8b238ff200234896a6df659fd3847b93"
    original = project / "evidence" / "trace-testbed-2026-10-29" / "captures" / run_id
    runs_root = tmp_path / "runs"
    retained = runs_root / run_id
    retained.mkdir(parents=True)
    for name in ("launch.json", "trajectory.json"):
        shutil.copyfile(original / name, retained / name)
    runtime = Runtime(tasks={}, runs_root=runs_root, cost_limit=1)

    report = runtime.score_trace(run_id)

    assert report["trace_id"] == run_id
    assert report["trace"] == json.loads((original / "trajectory.json").read_text())
    assert report["task_verifier"] is None
    assert "task_verifier" in report["missing_evidence"]


def test_scoring_a_failed_launch_without_a_trace_reports_the_missing_trace(tmp_path):
    run_id = "mcp-8b238ff200234896a6df659fd3847b93"
    runs_root = tmp_path / "runs"
    failed = runs_root / run_id
    failed.mkdir(parents=True)
    # A launch that failed before any trace was retained has launch_error.json and no
    # trajectory.json.
    (failed / "launch_error.json").write_text(
        json.dumps({"run_id": run_id, "error_type": "CalledProcessError"})
    )
    runtime = Runtime(tasks={}, runs_root=runs_root, cost_limit=1)

    with pytest.raises(ToolError, match=f"Trace unavailable for this run {run_id}"):
        runtime.score_trace(run_id)


def test_every_retained_trace_is_the_atif_version_the_package_states():
    """Harbor's model accepts ATIF 1.0 to 1.8; the README and report state v1.7."""
    evidence = Path(__file__).resolve().parents[1] / "evidence" / "trace-testbed-2026-10-29"
    traces = sorted(evidence.glob("captures*/*/trajectory.json")) + sorted(
        evidence.glob("live-controls/*/trajectory.json"))
    controls = json.loads((evidence / "live-controls" / "index.json").read_text())["controls"]
    retained_control_traces = sum(bool(row["trace"]) for row in controls)
    assert retained_control_traces == 26
    assert len(traces) == 22 + retained_control_traces
    versions = {path.parent.name: json.loads(path.read_text())["schema_version"] for path in traces}
    assert set(versions.values()) == {"ATIF-v1.7"}, versions
