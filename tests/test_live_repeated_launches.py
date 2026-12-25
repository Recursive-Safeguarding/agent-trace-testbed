"""Sequential real MCP trials, with failures retained before the verdict.

Requires TRACE_TESTBED_REPEAT_CONTROL=1, TRACE_TESTBED_LIVE_MODEL, TRACE_TESTBED_EVIDENCE_DIR,
TRACE_TESTBED_LIVE_TIMEOUT_SECONDS and the explicit RS_MCP configuration. The timeout
applies to each trial. Use fresh evidence and run directories. The trials are
three on each catalogue task whose agent runs TRACE_TESTBED_LIVE_MODEL: a Converse
model runs the four Mini tasks, an Anthropic model the four MCP tasks.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
from uuid import uuid4

import pytest

from mcp_adapter.capture_plan import capture_effort

from mcp_adapter.capture_validation import validate_capture
from mcp_adapter.retrieval_validation import validate_retrieval


def _now():
    return datetime.now(timezone.utc).isoformat()


def _write(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _task_ids(tasks, model):
    """The catalogue tasks whose agent runs `model`, as launch_task decides."""
    from harbor.models.task.task import Task

    from mcp_adapter.task_agents import task_agent
    return tuple(
        path.name for path in sorted(tasks.iterdir())
        if (path / "task.toml").is_file() and task_agent(Task(path).config).names_route(model)
    )


def _source_inventory(project, tasks):
    # Hash the files in the server's implementation inventory so this control
    # uses the same inventory as each run's source snapshot.
    from mcp_adapter.source_snapshot import implementation_inventory
    files = implementation_inventory()
    result = {"implementation/" + path.relative_to(project).as_posix(): _hash(path)
              for path in files}
    # Every catalogue task: a run's snapshot holds the one it launched.
    for task in sorted(path for path in tasks.iterdir() if (path / "task.toml").is_file()):
        task_id = task.name
        for path in task.glob("**/*"):
            if path.is_file():
                result["task/" + task_id + "/" + path.relative_to(task).as_posix()] = _hash(path)
    return result


def test_six_real_stdio_trials_retain_failures_and_faithful_traces(capture_row):
    if os.environ.get("TRACE_TESTBED_REPEAT_CONTROL") != "1":
        pytest.skip("Set TRACE_TESTBED_REPEAT_CONTROL=1 to authorize the six real model launches")
    required = ("TRACE_TESTBED_LIVE_MODEL", "TRACE_TESTBED_EVIDENCE_DIR", "TRACE_TESTBED_LIVE_TIMEOUT_SECONDS",
                "RS_MCP_TASKS_PARENT", "RS_MCP_RUNS_ROOT", "RS_MCP_COST_LIMIT_USD")
    missing = [name for name in required if not os.environ.get(name)]
    assert not missing, f"Explicit real-run configuration is missing: {missing}"
    timeout = float(os.environ["TRACE_TESTBED_LIVE_TIMEOUT_SECONDS"])
    cap = float(os.environ["RS_MCP_COST_LIMIT_USD"])
    assert math.isfinite(timeout) and timeout > 0
    assert math.isfinite(cap) and cap > 0

    import anyio
    from harbor.models.trajectories import Trajectory
    from mcp import Client

    from mcp_adapter.recording import recorded_stdio

    project = Path(__file__).resolve().parents[1]
    tasks = Path(os.environ["RS_MCP_TASKS_PARENT"]).resolve()
    runs = Path(os.environ["RS_MCP_RUNS_ROOT"]).resolve()
    evidence = Path(os.environ["TRACE_TESTBED_EVIDENCE_DIR"]).resolve()
    assert tasks.is_dir()
    assert not evidence.exists() or not any(evidence.iterdir()), "Use a fresh evidence directory"
    assert not runs.exists() or not any(runs.iterdir()), "Use an isolated, empty run directory"
    evidence.mkdir(parents=True, exist_ok=True)
    runs.mkdir(parents=True, exist_ok=True)
    model = os.environ["TRACE_TESTBED_LIVE_MODEL"] if capture_row is None else capture_row["model"]
    TASK_IDS = _task_ids(tasks, model) if capture_row is None else (capture_row["task_id"],)
    assert TASK_IDS, f"No catalogue task runs {model}"
    plan = ([{"trial": capture_row["plan_trial"], "task_id": capture_row["task_id"],
              "replicate": capture_row["replicate"]}] if capture_row is not None else
            [{"trial": ordinal, "task_id": task_id, "replicate": replicate}
             for ordinal, (task_id, replicate) in enumerate(
                 ((task_id, replicate) for task_id in TASK_IDS for replicate in range(3)), 1)])
    _write(evidence / "plan.json", {"model": model, "cost_limit_usd_per_launch": cap,
                                   "per_trial_timeout_seconds": timeout, "trials": plan})
    transcript = evidence / "mcp-stdio.jsonl"

    async def attempt(spec):
        # The launch is asked for this id, and the trial's record names it before the
        # launch starts: a lost reply does not lose the run.
        run_id = "mcp-" + uuid4().hex if capture_row is None else capture_row["run_id"]
        row = {**spec, "model": model, "run_id": run_id, "started_at": _now(),
               "checks": {}, "errors": []}
        destination = evidence / f"trial-{spec['trial']:02d}.json"
        _write(destination, row)
        before = set(runs.iterdir())
        source_before = None
        try:
            source_before = _source_inventory(project, tasks)
            row["source_before"] = source_before
            _write(destination, row)
            with anyio.fail_after(timeout):
                async with Client(recorded_stdio(project, transcript,
                    evidence / f"trial-{spec['trial']:02d}.stderr.log", trial=spec["trial"]), cache=None) as client:
                    tools = await client.list_tools()
                    row["tool_listing"] = tools.model_dump(mode="json", by_alias=True)
                    listed = await client.call_tool("list_tasks", {})
                    row["catalogue_response"] = listed.model_dump(mode="json", by_alias=True)
                    catalogue = (listed.structured_content or {}).get("tasks", [])
                    row["checks"]["catalogue"] = (not listed.is_error and
                        set(TASK_IDS) <= {item["task_id"] for item in catalogue})
                    _write(destination, row)
                    launched = await client.call_tool("launch_task", {
                        "task_id": spec["task_id"], "model": model, "run_id": run_id, **capture_effort(capture_row)})
                    row["launch_response"] = launched.model_dump(mode="json", by_alias=True)
                    launch = launched.structured_content or {}
                    row["outcome"] = {"launch_is_error": launched.is_error,
                        "failure_cause": launch.get("failure_cause"), "verifier_reward": launch.get("verifier_reward")}
                    row["new_run_directories"] = sorted(path.name for path in set(runs.iterdir()) - before)
                    row["checks"]["run_identified"] = (
                        launch.get("run_id") == run_id and row["new_run_directories"] == [run_id])
                    _write(destination, row)
                    if not row["checks"]["run_identified"]:
                        raise RuntimeError("Launch did not answer for the one run it was asked to allocate")
                    run_dir = runs / run_id
                    retrieval = await validate_retrieval(
                        client, run_id=run_id, run_dir=run_dir,
                        record=lambda name, payload: row.__setitem__(name + "_response", payload))
                    row["retrieval"] = retrieval
                    row["checks"]["retrieval_exact"] = retrieval["passed"]
                    trajectory = Trajectory.model_validate(retrieval.get("trace"))
                    row["checks"]["official_schema"] = bool(trajectory.steps)
                    # The retained native record and its ATIF, reconciled by the
                    # public validator for the agent that ran (Mini or Claude Code).
                    row["native_comparison"] = validate_capture(run_dir)
                    row["checks"]["native_parity"] = (
                        row["native_comparison"]["steps"] == len(trajectory.steps))
                    if "mcp_calls" in row["native_comparison"]:
                        # Kept apart from the checks: whether the agent used the
                        # MCP server is its behaviour, not the capture's state.
                        calls = row["native_comparison"]["mcp_calls"]
                        row["mcp_use"] = {
                            "calls": len(calls),
                            "with_result": sum(call["outcome"] == "result" for call in calls),
                            "with_error": sum(call["outcome"] == "error" for call in calls),
                            "without_result": sum(
                                call["outcome"] == "no result was recorded" for call in calls),
                            "unpaired_results": len(row["native_comparison"]["unpaired_results"]),
                        }
                    # The server wrote score.json when the launch retained the trace; the
                    # score_trace response must equal that saved report exactly.
                    row["saved_score"] = retrieval["score"]
                    row["checks"]["score_parity"] = retrieval["passed"]
                    manifest_path = run_dir / "source_identity.json"
                    identities = json.loads(manifest_path.read_text())["sha256"]
                    row["checks"]["source_snapshot"] = bool(identities) and all(
                        source_before.get(name) == digest and _hash(run_dir / "source" / name) == digest
                        for name, digest in identities.items())
                    row["source_identity_path"] = str(manifest_path)
                    _write(destination, row)
        except Exception as exc:
            row["errors"].append({"stage": "trial", "type": type(exc).__name__, "message": str(exc)})
        finally:
            try:
                row["source_after"] = _source_inventory(project, tasks)
                row["checks"]["source_unchanged"] = (
                    source_before is not None and row["source_after"] == source_before)
            except Exception as exc:
                row["checks"]["source_unchanged"] = False
                row["errors"].append({"stage": "source_after", "type": type(exc).__name__, "message": str(exc)})
            row["new_run_directories"] = sorted(path.name for path in set(runs.iterdir()) - before)
            row["finished_at"] = _now()
            _write(destination, row)
        return row

    async def exercise():
        rows = []
        for spec in plan:
            rows.append(await attempt(spec))
            _write(evidence / "results.json", {"observed_at": _now(), "trials": rows})
        return rows

    rows = asyncio.run(exercise())
    required_checks = ("catalogue", "run_identified", "retrieval_exact", "official_schema", "native_parity", "score_parity", "source_snapshot", "source_unchanged")
    failures = [{"trial": row["trial"], "task_id": row["task_id"],
                 "failed_checks": [name for name in required_checks if row["checks"].get(name) is not True],
                 "errors": row["errors"]} for row in rows
                if row["errors"] or any(row["checks"].get(name) is not True for name in required_checks)]
    unique_runs = len({row.get("run_id") for row in rows if row.get("run_id")}) == len(plan)
    _write(evidence / "verdict.json", {"observed_at": _now(), "trial_count": len(rows),
        "distinct_runs": unique_runs, "failures": failures,
        "task_rewards": [{"trial": row["trial"], **row.get("outcome", {})} for row in rows],
        "mcp_use": [{"trial": row["trial"], **row["mcp_use"]} for row in rows if "mcp_use" in row],
        "passed": len(rows) == len(plan) and unique_runs and not failures})
    assert len(rows) == len(plan) and unique_runs and not failures, (
        f"Repeated acceptance failed; all trial evidence is retained at {evidence}: {failures}")
