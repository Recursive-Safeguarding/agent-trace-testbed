"""One paid real cancellation control; opt in explicitly and never auto-rerun.

Mini cancellation follows a recorded native assistant call; execution may not
yet have begun. Claude cancellation follows a completed native MCP call/result pair.
The SDK owns the cancellation notification, transport and live session.
The client supplies the run id itself, so recovering the cancelled run needs
no access to the server's filesystem.
"""

import asyncio
import json
import math
import os
from pathlib import Path
import re
from uuid import uuid4

import pytest

from mcp_adapter.capture_plan import capture_effort

from mcp_adapter.capture_validation import compare_native
from mcp_adapter.recording import recorded_stdio
from tests.test_live_repeated_launches import (
    _hash, _now, _source_inventory, _write,
)


def test_real_interrupted_launch_retains_retrievable_partial_trajectory(capture_row):
    if os.environ.get("TRACE_TESTBED_INTERRUPT_CONTROL") != "1":
        pytest.skip("Set TRACE_TESTBED_INTERRUPT_CONTROL=1 to authorize one real interruption launch")
    required = ("TRACE_TESTBED_LIVE_MODEL", "TRACE_TESTBED_INTERRUPT_TASK_ID", "TRACE_TESTBED_EVIDENCE_DIR",
        "TRACE_TESTBED_LIVE_TIMEOUT_SECONDS", "TRACE_TESTBED_INTERRUPT_FINALIZE_TIMEOUT_SECONDS",
        "RS_MCP_TASKS_PARENT", "RS_MCP_RUNS_ROOT", "RS_MCP_COST_LIMIT_USD",
        "AWS_BEARER_TOKEN_BEDROCK", "AWS_REGION", "AWS_DEFAULT_REGION")
    missing = [name for name in required if not os.environ.get(name)]
    assert not missing, f"Explicit live interruption configuration missing: {missing}"
    timeout = float(os.environ["TRACE_TESTBED_LIVE_TIMEOUT_SECONDS"])
    finalize_timeout = float(os.environ["TRACE_TESTBED_INTERRUPT_FINALIZE_TIMEOUT_SECONDS"])
    cap = float(os.environ["RS_MCP_COST_LIMIT_USD"])
    assert all(math.isfinite(value) and value > 0 for value in (timeout, finalize_timeout, cap))

    import anyio
    from harbor.models.trajectories import Trajectory
    from mcp import Client

    project = Path(__file__).resolve().parents[1]
    tasks = Path(os.environ["RS_MCP_TASKS_PARENT"]).resolve(strict=True)
    runs = Path(os.environ["RS_MCP_RUNS_ROOT"]).resolve()
    evidence = Path(os.environ["TRACE_TESTBED_EVIDENCE_DIR"]).resolve()
    assert runs != evidence and not runs.is_relative_to(evidence) and not evidence.is_relative_to(runs)
    assert not evidence.exists() or not any(evidence.iterdir()), "Use a fresh evidence directory"
    assert not runs.exists() or not any(runs.iterdir()), "Use an isolated empty runs directory"
    evidence.mkdir(parents=True, exist_ok=True)
    runs.mkdir(parents=True, exist_ok=True)
    transcript = evidence / "mcp-stdio.jsonl"
    destination = evidence / "interruption.json"
    # The client, not the server, owns this handle; it survives cancellation.
    run_id = capture_row["run_id"] if capture_row is not None else (
        os.environ.get("TRACE_TESTBED_INTERRUPT_RUN_ID") or ("mcp-" + uuid4().hex))
    assert re.fullmatch(r"mcp-[0-9a-f]{32}", run_id), (
        "TRACE_TESTBED_INTERRUPT_RUN_ID must be mcp- followed by 32 lowercase hex characters; "
        "the server refuses any other form before the launch starts"
    )
    row = {"started_at": _now(), "task_id": (os.environ["TRACE_TESTBED_INTERRUPT_TASK_ID"] if capture_row is None
                                              else capture_row["task_id"]),
        "model": (os.environ["TRACE_TESTBED_LIVE_MODEL"] if capture_row is None else capture_row["model"]), "cost_limit_usd": cap,
        "client_supplied_run_id": run_id,
        "checkpoint_timeout_seconds": timeout, "finalize_timeout_seconds": finalize_timeout,
        "checks": {}, "errors": [], "read_errors": []}
    _write(destination, row)
    read_failures = set()

    def save():
        _write(destination, row)

    def error(stage, exc):
        row["errors"].append({"observed_at": _now(), "stage": stage,
            "type": type(exc).__name__, "message": str(exc)})
        save()

    def read_json(path):
        try:
            return json.loads(path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            key = (str(path), type(exc).__name__)
            if key not in read_failures:
                read_failures.add(key)
                row["read_errors"].append({"observed_at": _now(), "path": str(path),
                    "type": type(exc).__name__, "message": str(exc)})
                save()
            return None

    def frames():
        return [json.loads(line) for line in transcript.read_text().splitlines()] if transcript.exists() else []

    def durable_calls(native):
        """The assistant calls the checkpoint holds, with or without results.

        The call is recorded before dispatch; execution may not yet have begun.
        Its result may legitimately land after cancellation. The comparison
        below rejects new calls since the saved checkpoint, not later results
        for calls already recorded there.
        """
        return [call["id"] for message in native.get("messages", [])
                if message.get("role") == "assistant"
                for call in message.get("tool_calls") or []]

    def executed_pairs(native):
        calls = {call["id"] for message in native.get("messages", [])
            if message.get("role") == "assistant" for call in message.get("tool_calls", [])}
        pairs = []
        for message in native.get("messages", []):
            if message.get("role") != "tool" or message.get("tool_call_id") not in calls:
                continue
            try:
                result = json.loads(message["content"])
            except (TypeError, json.JSONDecodeError):
                continue
            if (isinstance(result, dict) and isinstance(result.get("returncode"), int)
                and result.get("exception_info") != "action was not executed"):
                pairs.append({"call_id": message["tool_call_id"], "result": result})
        return pairs

    async def exercise():
        launch = None
        source_before = _source_inventory(project, tasks)
        row["source_before"] = source_before
        save()
        try:
            with anyio.fail_after(timeout + finalize_timeout):
                async with Client(recorded_stdio(project, transcript,
                    evidence / "server.stderr.log", trial="interruption"), cache=None) as client:
                    listed = await client.call_tool("list_tasks", {})
                    row["catalogue_response"] = listed.model_dump(mode="json", by_alias=True)
                    row["checks"]["catalogue"] = (not listed.is_error and row["task_id"] in {
                        item["task_id"] for item in (listed.structured_content or {}).get("tasks", [])})
                    save()
                    if not row["checks"]["catalogue"]:
                        raise RuntimeError("The real catalogue does not contain the requested task")
                    launch = asyncio.create_task(client.call_tool("launch_task", {
                        "task_id": row["task_id"], "model": row["model"],
                        "run_id": run_id, **capture_effort(capture_row)}))
                    native_path, checkpoint, run_dir = None, None, None
                    with anyio.fail_after(timeout):
                        while True:
                            new_runs = sorted(path for path in runs.iterdir() if path.is_dir())
                            row["new_run_directories"] = [path.name for path in new_runs]
                            if len(new_runs) > 1:
                                raise RuntimeError("A single launch allocated multiple runs")
                            if launch.done():
                                row["invalid_control"] = "Launch settled before a native call checkpoint"
                                result = launch.result()
                                row["launch_response"] = result.model_dump(mode="json", by_alias=True)
                                save()
                                raise RuntimeError(row["invalid_control"])
                            if new_runs:
                                if new_runs[0].name != run_id:
                                    raise RuntimeError(
                                        "The launch did not use the client-supplied run id")
                                run_dir = new_runs[0]
                                candidates = sorted(run_dir.glob("harbor/*/agent/mini-swe-agent.trajectory.json"))
                                if len(candidates) > 1:
                                    raise RuntimeError("Ambiguous native trajectory checkpoint")
                                if candidates:
                                    native_path = candidates[0]
                                    native = read_json(native_path)
                                    if native:
                                        finished = (native.get("info", {}).get("exit_status") or any(
                                            message.get("role") == "exit" for message in native.get("messages", [])))
                                        if finished or (run_dir / "launch.json").exists():
                                            _write(evidence / "native-before-cancel.json", native)
                                            row["invalid_control"] = "Native execution finished before cancellation"
                                            save()
                                            raise RuntimeError(row["invalid_control"])
                                        calls = durable_calls(native)
                                        if calls:
                                            # The call is recorded before dispatch;
                                            # execution may not yet have begun.
                                            checkpoint = native
                                            _write(evidence / "native-before-cancel.json", checkpoint)
                                            row["checkpoint"] = {"observed_at": _now(),
                                                "native_path": str(native_path),
                                                "checkpoint_sha256": _hash(evidence / "native-before-cancel.json"),
                                                "durable_calls": calls,
                                                "executed_pairs_at_checkpoint": executed_pairs(native)}
                                            row["checks"]["real_checkpoint"] = True
                                            save()
                                            break
                            # The durable agent replaces the checkpoint atomically;
                            # poll for the first recorded assistant call.
                            await asyncio.sleep(0.1)

                    if launch.done():
                        row["invalid_control"] = "Launch settled at the cancellation boundary"
                        save()
                        raise RuntimeError(row["invalid_control"])
                    latest = read_json(native_path)
                    if latest is None:
                        raise RuntimeError("Native checkpoint became unreadable at the cancellation boundary")
                    if (latest.get("info", {}).get("exit_status") or any(
                        message.get("role") == "exit" for message in latest.get("messages", []))
                        or (run_dir / "launch.json").exists()):
                        row["invalid_control"] = "Native execution finished at the cancellation boundary"
                        save()
                        raise RuntimeError(row["invalid_control"])
                    row["cancel_requested_at"] = _now()
                    save()
                    launch.cancel()
                    try:
                        await launch
                    except asyncio.CancelledError:
                        row["checks"]["sdk_call_cancelled"] = True
                        row["launch_waiter_outcome"] = "CancelledError"
                    save()
                    wire = frames()
                    requests = [frame for frame in wire
                        if frame["direction"] == "client_to_server_sent"
                        and frame["message"].get("method") == "tools/call"
                        and frame["message"].get("params", {}).get("name") == "launch_task"]
                    if len(requests) != 1:
                        raise RuntimeError("The transcript does not contain exactly one sent launch request")
                    request_id = requests[0]["message"]["id"]
                    cancellations = [frame for frame in wire
                        if frame["direction"] == "client_to_server_sent"
                        and frame["message"].get("method") == "notifications/cancelled"
                        and frame["message"].get("params", {}).get("requestId") == request_id]
                    row["launch_request_id"] = request_id
                    row["cancellation_frames"] = cancellations
                    row["checks"]["wire_cancellation"] = len(cancellations) == 1
                    responses = [frame for frame in wire if frame["direction"] == "server_to_client"
                        and frame["message"].get("id") == request_id]
                    row["checks"]["no_completed_launch_response"] = not responses
                    save()

                    alive = await client.call_tool("list_tasks", {})
                    row["post_cancel_catalogue_response"] = alive.model_dump(mode="json", by_alias=True)
                    row["checks"]["same_session_alive"] = not alive.is_error
                    save()
                    atif_path = native_path.parent / "trajectory.json"
                    trial_result_path = native_path.parent.parent / "result.json"
                    with anyio.move_on_after(finalize_timeout):
                        while not (atif_path.is_file() and trial_result_path.is_file()
                                   and (run_dir / "launch_error.json").is_file()):
                            await asyncio.sleep(0.1)
                    row["finalization_paths"] = {"atif": str(atif_path), "trial_result": str(trial_result_path)}
                    for name, path in (("launch_error", run_dir / "launch_error.json"),
                        ("trial_result", trial_result_path), ("launch_record", run_dir / "launch.json")):
                        if path.is_file():
                            row[name] = read_json(path)
                    row["checks"]["harbor_finalized"] = atif_path.is_file() and trial_result_path.is_file()
                    failure = row.get("launch_error") or {}
                    row["checks"]["interruption_record"] = (failure.get("run_id") == run_dir.name and (
                        failure.get("error_type") in {"CancelledError", "Cancelled", "CancellationError"}))
                    row["checks"]["not_completed"] = not (run_dir / "launch.json").exists()
                    save()
                    # Recovery uses only the client-supplied handle, never the
                    # server's filesystem.
                    response = await client.call_tool("get_trace", {"run_id": run_id})
                    row["get_trace_response"] = response.model_dump(mode="json", by_alias=True)
                    row["checks"]["get_trace"] = not response.is_error
                    save()
                    trajectory = Trajectory.model_validate(response.structured_content)
                    row["checks"]["official_schema"] = bool(trajectory.steps)
                    native = json.loads(native_path.read_text())
                    _write(evidence / "native-after-cancel.json", native)
                    row["native_exit_status"] = native.get("info", {}).get("exit_status")
                    row["checks"]["native_not_submitted"] = (
                        row["native_exit_status"] != "Submitted" and not any(
                            message.get("role") == "exit" and
                            message.get("extra", {}).get("exit_status") == "Submitted"
                            for message in native.get("messages", [])))
                    row["executed_calls_recorded_since_checkpoint"] = [
                        pair["call_id"] for pair in executed_pairs(native)
                        if pair["call_id"] not in set(row["checkpoint"]["durable_calls"])]
                    # Compare with the checkpoint read just before cancellation was
                    # requested; results may still arrive for calls already in it.
                    checkpoint_ids = set(durable_calls(latest))
                    row["new_calls_since_checkpoint"] = [
                        call_id for call_id in durable_calls(native)
                        if call_id not in checkpoint_ids]
                    row["native_comparison"] = compare_native(native, trajectory)
                    row["checks"]["native_parity"] = True
                    row["checks"]["no_new_call_since_checkpoint"] = (
                        row["new_calls_since_checkpoint"] == [])
                    row["checks"]["checkpoint_preserved"] = (
                        native["messages"][:len(checkpoint["messages"])] == checkpoint["messages"])
                    upstream = Trajectory.model_validate_json(atif_path.read_text())
                    row["checks"]["upstream_trace_identity"] = (
                        trajectory.model_dump(mode="json") == upstream.model_dump(mode="json"))
                    save()
        except Exception as exc:
            error("interruption", exc)
        finally:
            if launch is not None and launch.done() and not launch.cancelled():
                try:
                    row["launch_response"] = launch.result().model_dump(mode="json", by_alias=True)
                except Exception as exc:
                    error("launch_waiter", exc)
            try:
                row["source_after"] = _source_inventory(project, tasks)
                row["checks"]["source_unchanged"] = row["source_after"] == source_before
            except Exception as exc:
                error("source_after", exc)
            row["finished_at"] = _now()
            save()

    asyncio.run(exercise())
    checks = ("catalogue", "real_checkpoint", "sdk_call_cancelled", "wire_cancellation",
        "no_completed_launch_response", "same_session_alive", "harbor_finalized",
        "interruption_record", "not_completed", "native_not_submitted", "get_trace", "official_schema", "native_parity",
        "no_new_call_since_checkpoint", "checkpoint_preserved",
        "upstream_trace_identity", "source_unchanged")
    failures = [name for name in checks if row["checks"].get(name) is not True]
    _write(evidence / "verdict.json", {"observed_at": _now(), "passed": not failures and not row["errors"],
        "failed_checks": failures, "errors": row["errors"], "invalid_control": row.get("invalid_control")})
    assert not failures and not row["errors"], f"Interruption evidence retained at {evidence}: {failures}; {row['errors']}"


def test_claude_code_cancellation_retains_an_executed_mcp_action(capture_row):
    model = os.environ.get("TRACE_TESTBED_MCP_AGENT_MODEL") if capture_row is None else capture_row["model"]
    if os.environ.get("TRACE_TESTBED_CLAUDE_INTERRUPT_CONTROL") != "1" or not model:
        pytest.skip("Set TRACE_TESTBED_CLAUDE_INTERRUPT_CONTROL and TRACE_TESTBED_MCP_AGENT_MODEL for this live control")
    required = ("TRACE_TESTBED_EVIDENCE_DIR", "TRACE_TESTBED_LIVE_TIMEOUT_SECONDS",
                "TRACE_TESTBED_INTERRUPT_FINALIZE_TIMEOUT_SECONDS", "RS_MCP_TASKS_PARENT",
                "RS_MCP_RUNS_ROOT", "RS_MCP_COST_LIMIT_USD", "AWS_BEARER_TOKEN_BEDROCK",
                "AWS_REGION", "AWS_DEFAULT_REGION")
    missing = [name for name in required if not os.environ.get(name)]
    assert not missing, f"The real cancellation control requires configuration: {missing}"

    import anyio
    from mcp import Client

    from mcp_adapter.capture_validation import validate_capture

    project = Path(__file__).resolve().parents[1]
    runs = Path(os.environ["RS_MCP_RUNS_ROOT"]).resolve()
    evidence = Path(os.environ["TRACE_TESTBED_EVIDENCE_DIR"]).resolve()
    # scripts/run_capture_row.py makes the evidence folder before it starts pytest; as the Mini driver does, an empty folder is
    # fresh, and one that holds anything is stale evidence.
    assert not evidence.exists() or not any(evidence.iterdir()), "Use a fresh evidence directory"
    evidence.mkdir(parents=True, exist_ok=True)
    runs.mkdir(parents=True, exist_ok=True)
    assert not any(runs.iterdir()), "Use an isolated empty runs directory"
    run_id = "mcp-" + uuid4().hex if capture_row is None else capture_row["run_id"]
    run = runs / run_id
    transcript = evidence / "mcp-stdio.jsonl"
    row = {"started_at": _now(), "run_id": run_id, "model": model,
           "task_id": "mcp-workspace-sum" if capture_row is None else capture_row["task_id"]}

    def events(path):
        result = []
        for line in path.read_text().splitlines():
            try:
                result.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return result

    def mcp_calls_and_results(records):
        calls, results = set(), set()
        for event in records:
            content = (event.get("message") or {}).get("content")
            for block in content if isinstance(content, list) else ():
                if not isinstance(block, dict):
                    continue
                if (event.get("type") == "assistant" and block.get("type") == "tool_use"
                        and (block.get("name") or "").startswith("mcp__")):
                    calls.add(block.get("id"))
                if event.get("type") == "user" and block.get("type") == "tool_result":
                    results.add(block.get("tool_use_id"))
        return calls, results

    async def exercise():
        timeout = float(os.environ["TRACE_TESTBED_LIVE_TIMEOUT_SECONDS"])
        finalize = float(os.environ["TRACE_TESTBED_INTERRUPT_FINALIZE_TIMEOUT_SECONDS"])
        with anyio.fail_after(timeout + finalize):
            async with Client(recorded_stdio(project, transcript, evidence / "launch.stderr.log",
                                             trial="claude-cancellation"), cache=None) as client:
                launch = asyncio.create_task(client.call_tool("launch_task", {
                    "task_id": row["task_id"], "model": model, "run_id": run_id, **capture_effort(capture_row)}))
                with anyio.fail_after(timeout):
                    while True:
                        if launch.done():
                            raise RuntimeError("INVALID CONTROL: launch finished before an MCP result")
                        sessions = sorted(run.glob("harbor/*/agent/sessions/projects/*/*.jsonl"))
                        if len(sessions) > 1:
                            raise RuntimeError("More than one Claude Code session was recorded")
                        if sessions:
                            calls, results = mcp_calls_and_results(events(sessions[0]))
                            if calls & results:
                                break
                        await asyncio.sleep(0.1)
                if launch.done():
                    raise RuntimeError("INVALID CONTROL: launch finished at the cancellation boundary")
                row["checkpoint_mcp_calls"] = sorted(calls)
                row["checkpoint_completed_calls"] = sorted(calls & results)
                row["cancel_requested_at"] = _now()
                _write(evidence / "cancellation.json", row)
                launch.cancel()
                try:
                    await launch
                except asyncio.CancelledError:
                    row["sdk_cancelled"] = True
                with anyio.fail_after(finalize):
                    while not ((run / "launch_error.json").is_file()
                               and (run / "trajectory.json").is_file()):
                        await asyncio.sleep(0.1)
                alive = await client.call_tool("list_tasks", {})
                assert not alive.is_error, "The MCP session stopped after cancellation"
            async with Client(recorded_stdio(project, transcript, evidence / "retrieve.stderr.log",
                                             trial="claude-cancellation-retrieval"), cache=None) as client:
                trace = await client.call_tool("get_trace", {"run_id": run_id})
                score = await client.call_tool("score_trace", {"run_id": run_id})
                assert not trace.is_error and not score.is_error, (trace, score)
                row["trace"] = trace.structured_content
                row["score"] = score.structured_content

    try:
        asyncio.run(exercise())
        failure = json.loads((run / "launch_error.json").read_text())
        capture = validate_capture(run)
        row["failure"] = failure
        row["capture"] = capture
        assert row.get("sdk_cancelled") is True, row
        frames = [json.loads(line) for line in transcript.read_text().splitlines()]
        requests = [frame for frame in frames if frame["direction"] == "client_to_server_sent"
                    and frame["message"].get("method") == "tools/call"
                    and frame["message"].get("params", {}).get("name") == "launch_task"]
        assert len(requests) == 1, requests
        request_id = requests[0]["message"]["id"]
        assert any(frame["direction"] == "client_to_server_sent"
                   and frame["message"].get("method") == "notifications/cancelled"
                   and frame["message"].get("params", {}).get("requestId") == request_id
                   for frame in frames), "The MCP cancellation notification was not sent"
        assert failure["failure_cause"] == "cancelled" and failure["trace_status"] == "retained", failure
        assert not (run / "launch.json").exists()
        assert set(row["checkpoint_completed_calls"]) <= {
            call["call_id"] for call in capture["mcp_calls"] if call["outcome"] == "result"}
        assert {call["call_id"] for call in capture["mcp_calls"]} <= set(row["checkpoint_mcp_calls"]), capture
        assert row["score"] == json.loads((run / "score.json").read_text())
    finally:
        row["finished_at"] = _now()
        _write(evidence / "cancellation.json", row)
