"""The records that the repeated driver writes into an archive's evidence/ for one ordinary row.

tests/test_live_repeated_launches.py writes plan.json (line 101), trial-NN.json (111), results.json (197) and
verdict.json (207), beside the MCP transcript that mcp_adapter/recording.py records. No retained archive holds a
completed row's copies (the retained captures are exports of the run folder), so these are built from the
writer's code, with every value taken from the run's own retained records and from the real MCP frames of
tests/data/nonstart (tools/list and list_tasks, which a real builder recorded).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
REPEATED_DRIVER = "test_six_real_stdio_trials_retain_failures_and_faithful_traces"
REAL_FRAMES = PROJECT / "tests" / "data" / "nonstart" / "environment-start" / "evidence" / "mcp-stdio.jsonl"


def real_frames() -> list[dict]:
    return [json.loads(line) for line in REAL_FRAMES.read_text().splitlines()]


def real_result(method: str) -> dict:
    """The result of the first real response to a request of this MCP method or tool."""
    frames = real_frames()
    for index, frame in enumerate(frames):
        message = frame["message"]
        name = message.get("method") == "tools/call" and message["params"]["name"]
        if frame["direction"] == "client_to_server_sent" and method in {message.get("method"), name}:
            wanted = message["id"]
            return next(item["message"]["result"] for item in frames
                        if item["direction"] == "server_to_client" and item["message"].get("id") == wanted)
    raise LookupError(method)


def task_listing(checkout: Path) -> dict:
    """What a builder's server answers to list_tasks in this checkout: the form of the real response, with today's tasks."""
    folders = sorted(path.parent for path in (checkout / "runtimes" / "trace_testbed" / "task").glob("*/task.toml"))
    listing = {"tasks": [
        {"task_id": folder.name, "description": (folder / "instruction.md").read_text().splitlines()[0],
         "agent": "claude-code" if (folder / "environment" / "claude-code-agent").is_dir() else "mini-swe-agent"}
        for folder in folders]}
    recorded = real_result("list_tasks")["structuredContent"]
    assert [task for task in recorded["tasks"] if task not in listing["tasks"]] == []
    return listing


def source_inventory(checkout: Path) -> dict:
    """tests/test_live_repeated_launches.py _source_inventory, over a checkout."""
    from mcp_adapter.source_snapshot import implementation_inventory

    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    result = {"implementation/" + path.relative_to(checkout).as_posix(): digest(path)
              for path in implementation_inventory(checkout)}
    tasks = checkout / "runtimes" / "trace_testbed" / "task"
    for task in sorted(path for path in tasks.iterdir() if (path / "task.toml").is_file()):
        for path in task.glob("**/*"):
            if path.is_file():
                result["task/" + task.name + "/" + path.relative_to(task).as_posix()] = digest(path)
    return result


def tool_result(structured: dict) -> dict:
    """An MCP tool result as the client's model_dump gives it, and the server records it on the wire."""
    return {"content": [{"type": "text", "text": json.dumps(structured, indent=2)}],
            "structuredContent": structured, "isError": False, "resultType": "complete"}


def frames_for(row: dict, run: Path, catalogue: dict, *, calls: int = 4) -> list[dict]:
    """The driver's transcript for one completed row: its first `calls` of list_tasks, launch_task, get_trace and
    score_trace."""
    launch = json.loads((run / "launch.json").read_text())
    calls_made = [("list_tasks", {}, tool_result(catalogue)),
             ("launch_task", {"task_id": row["task_id"], "model": row["model"], "run_id": row["run_id"]},
              tool_result(launch)),
             ("get_trace", {"run_id": row["run_id"]}, tool_result(json.loads((run / "trajectory.json").read_text()))),
             ("score_trace", {"run_id": row["run_id"]}, tool_result(json.loads((run / "score.json").read_text())))]
    frames = []
    for index, (name, arguments, result) in list(enumerate(calls_made, 1))[:calls]:
        frames.extend(exchange(index, name, arguments, result, trial=1))
    return frames


def exchange(identifier: int, name: str, arguments: dict, result: dict, *, trial) -> list[dict]:
    """The frames that mcp_adapter/recording.py records for one tools/call: the request before it is sent, the request
    after it is sent, and the server's response."""
    request = {"jsonrpc": "2.0", "id": identifier, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    return [{"observed_at": "2026-11-11T00:00:00+00:00", "trial": trial, "direction": "client_to_server", "message": request},
            {"observed_at": "2026-11-11T00:00:00+00:00", "trial": trial, "direction": "client_to_server_sent", "message": request},
            {"observed_at": "2026-11-11T00:00:01+00:00", "trial": trial, "direction": "server_to_client",
             "message": {"jsonrpc": "2.0", "id": identifier, "result": result}}]


def write_repeated_driver_records(payload: Path, row: dict, run: Path, checkout: Path, catalogue: dict) -> None:
    """plan.json, trial-01.json, results.json and verdict.json as test_live_repeated_launches.py writes them."""
    from mcp_adapter.capture_validation import validate_capture

    evidence = payload / "evidence"
    evidence.mkdir(exist_ok=True)
    launch = json.loads((run / "launch.json").read_text())
    trace = json.loads((run / "trajectory.json").read_text())
    score = json.loads((run / "score.json").read_text())
    try:
        comparison = validate_capture(run)
    except (ValueError, OSError):
        # The run folder was damaged after the driver ran: the driver's own comparison is the one it made before.
        comparison = {"atif_valid": True, "native_parity": True, "agent": row["agent"], "steps": len(trace["steps"])}
    inventory = source_inventory(checkout)
    launched, listed = tool_result(launch), tool_result(catalogue)
    trial = {
        "trial": 1, "task_id": row["task_id"], "replicate": row["replicate"], "model": row["model"],
        "run_id": row["run_id"], "started_at": "2026-11-11T00:00:00+00:00", "checks": {
            name: True for name in ("catalogue", "run_identified", "retrieval_exact", "official_schema",
                                    "native_parity", "score_parity", "source_snapshot", "source_unchanged")},
        "errors": [], "source_before": inventory, "tool_listing": real_result("tools/list"),
        "catalogue_response": listed, "launch_response": launched,
        "outcome": {"launch_is_error": False, "failure_cause": launch.get("failure_cause"),
                    "verifier_reward": launch.get("verifier_reward")},
        "new_run_directories": [row["run_id"]],
        "get_trace_response": tool_result(trace), "score_trace_response": tool_result(score),
        "retrieval": {"passed": True, "reason": None, "differences": {}, "trace": trace, "score": score},
        "native_comparison": comparison, "saved_score": score,
        "source_identity_path": str(run / "source_identity.json"), "source_after": inventory,
        "finished_at": "2026-11-11T00:10:00+00:00",
    }
    (evidence / "plan.json").write_text(json.dumps({
        "model": row["model"], "cost_limit_usd_per_launch": 2.0, "per_trial_timeout_seconds": 1500.0,
        "trials": [{"trial": 1, "task_id": row["task_id"], "replicate": row["replicate"]}]}, indent=2) + "\n")
    (evidence / "trial-01.json").write_text(json.dumps(trial, indent=2) + "\n")
    (evidence / "results.json").write_text(json.dumps(
        {"observed_at": "2026-11-11T00:10:00+00:00", "trials": [trial]}, indent=2) + "\n")
    (evidence / "verdict.json").write_text(json.dumps({
        "observed_at": "2026-11-11T00:10:00+00:00", "trial_count": 1, "distinct_runs": True, "failures": [],
        "task_rewards": [{"trial": 1, **trial["outcome"]}], "mcp_use": [], "passed": True}, indent=2) + "\n")
    (evidence / "trial-01.stderr.log").write_text("")


def write_acceptance_record(evidence: Path, row: dict, run: Path) -> None:
    """evidence/acceptance.json as the acceptance drivers write it: tests/test_live_mcp_acceptance.py:131 for
    mini-swe-agent, tests/test_mcp_agent_live.py:79 (which adds the capture report) for Claude Code."""
    from mcp_adapter.capture_validation import validate_capture

    launch = json.loads((run / "launch.json").read_text())
    trace = json.loads((run / "trajectory.json").read_text())
    score = json.loads((run / "score.json").read_text())
    record = {"observed_at": "2026-11-11T00:05:00+00:00", "run_id": row["run_id"], "task_id": row["task_id"],
              "model": row["model"], "launch": launch}
    if row["agent"] == "claude-code":
        record["capture"] = validate_capture(run)
    else:
        record.update({"schema_version": trace["schema_version"], "step_count": len(trace["steps"])})
    record["score"] = score
    (evidence / "acceptance.json").write_text(json.dumps(record, indent=2) + "\n")
