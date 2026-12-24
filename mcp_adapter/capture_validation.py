"""Offline validation of retained Harbor ATIF and native agent captures."""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic_core import to_jsonable_python

from mcp_adapter.capture_census import strict_loads

if TYPE_CHECKING:
    from harbor.models.trajectories import Trajectory


def same_json(left, right) -> bool:
    """Whether two values are the same JSON value.

    Python's == calls True and 1 equal, and 1 and 1.0; JSON does not. Two values
    are the same when they serialise to the same text with sorted keys, so a
    number the native record holds is not accepted as a boolean in the trace.
    Harbor's models serialise through pydantic-core, as they do everywhere else.
    """
    return (json.dumps(left, sort_keys=True, default=to_jsonable_python)
            == json.dumps(right, sort_keys=True, default=to_jsonable_python))


def compare_native(native: dict, trajectory: Trajectory) -> dict:
    """Require unchanged native calls, results, feedback and their ordering."""
    native_calls, native_results, feedback = [], [], []
    for index, message in enumerate(native["messages"]):
        if message.get("role") == "assistant":
            for call in message.get("tool_calls") or []:
                arguments = call["function"]["arguments"]
                native_calls.append((call["id"], call["function"]["name"],
                                     strict_loads(arguments) if isinstance(arguments, str) else arguments))
        elif message.get("role") == "tool":
            native_results.append((message["tool_call_id"], message["content"]))
        elif message.get("role") == "user" and index > 1:
            feedback.append(message["content"])
    actual_calls, actual_results, actual_feedback = [], [], []
    for step in trajectory.steps:
        step_call_ids = {call.tool_call_id for call in step.tool_calls or []}
        for call in step.tool_calls or []:
            actual_calls.append((call.tool_call_id, call.function_name, call.arguments))
        if step.observation:
            for result in step.observation.results:
                if result.source_call_id is None:
                    actual_feedback.append(result.content)
                else:
                    if result.source_call_id not in step_call_ids:
                        raise ValueError(f"ATIF moved the result of {result.source_call_id} away from its call")
                    actual_results.append((result.source_call_id, result.content))
    if not same_json(actual_calls, native_calls):
        raise ValueError("ATIF changed or omitted native calls or ordering")
    if not same_json(actual_results, native_results):
        raise ValueError("ATIF changed native result IDs, content or ordering")
    if not same_json(actual_feedback, feedback):
        raise ValueError("ATIF changed or linked native user feedback")
    unavailable_actions = []
    recorded = dict(native_results)
    for call_id, _function, _arguments in native_calls:
        content = recorded.get(call_id)
        if content is None:
            unavailable_actions.append(
                {"call_id": call_id, "reason": "no result was recorded"})
            continue
        try:
            parsed = strict_loads(content)   # a text that repeats a key is not the formatter's JSON
        except (TypeError, ValueError, RecursionError):
            continue
        if isinstance(parsed, dict) and parsed.get("exception_info") == "action was not executed":
            # The upstream formatter's placeholder says that no result was
            # available for this call. It does not establish that the command
            # did not run: mini-swe-agent raises its submission exception after
            # the command has completed. The result is therefore unavailable,
            # never a proven nonexecution.
            unavailable_actions.append({
                "call_id": call_id,
                "reason": "the recorded result does not establish execution",
                "result": parsed,
            })
    return {"native_call_count": len(native_calls),
            "native_result_count": len(native_results),
            "unlinked_feedback_count": len(feedback),
            "unavailable_actions": unavailable_actions,
            "native_exit_status": native.get("info", {}).get("exit_status")}



# Claude Code names an MCP server's tool mcp__<server>__<tool>; the MCP server
# identifies itself in each result's _meta (MCP specification, "_meta").
MCP_TOOL_PREFIX = "mcp__"
MCP_SERVER_INFO = "io.modelcontextprotocol/serverInfo"


def _record_unique(records: dict, key: str, value: object, label: str) -> None:
    if key in records and not same_json(records[key], value):
        raise ValueError(f"Conflicting repeated {label} {key}")
    records[key] = value


def _occurrences(trajectory: Trajectory) -> tuple[Counter, Counter]:
    """How many times each call ID, and each result's call ID (None for a result of no call), occurs in a trace."""
    calls, results = Counter(), Counter()
    for step in trajectory.steps:
        calls.update(call.tool_call_id for call in step.tool_calls or [])
        if step.observation:
            results.update(result.source_call_id for result in step.observation.results)
    return calls, results


def _claude_code_record(events: list[dict]) -> tuple[dict, dict, dict]:
    """The calls and results Harbor's converter reads from a Claude Code session.

    Order events by timestamp, preserving file order for ties. Identical
    entries collapse; conflicting entries with the same call ID are refused.
    The first event of a result after its call, the one Harbor keeps, also
    gives Claude Code's own record of the result.
    Only assistant/user messages carry the tool record; request-blob events
    repeat results and are not part of that record.
    """
    calls, results, records = {}, {}, {}
    for event in sorted(events, key=lambda event: event.get("timestamp", "")):
        kind = event.get("type")
        if kind not in ("assistant", "user"):
            continue
        content = (event.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else ():
            if not isinstance(block, dict):
                continue
            if kind == "assistant" and block.get("type") == "tool_use":
                call_id = block.get("id") or block.get("tool_use_id")
                if call_id:
                    _record_unique(calls, call_id, block, "native call")
            elif kind == "user" and block.get("type") == "tool_result":
                call_id = block.get("tool_use_id")
                if call_id:
                    _record_unique(results, call_id, (block, event.get("mcpMeta")), "native result")
                    if call_id in calls:
                        records.setdefault(call_id, event.get("toolUseResult"))
    return calls, results, records


def _result_from_log(block: dict, record: object) -> tuple[str | None, dict | None]:
    """The text and the extra fields that a logged result has in ATIF, worked out from the log alone.

    Harbor 0.25.0 shows the content, then the fields of Claude Code's own record of the result
    (toolUseResult) under labels, then a line for an error. It keeps that record and the result
    itself as metadata (agents/installed/claude_code.py, _format_tool_result).
    """
    content = block.get("content")
    items = content if isinstance(content, list) else ["" if content is None else content]
    parts = [(item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)).strip() for item in items]
    metadata, extra = {}, {}
    if isinstance(record, dict) and record:
        metadata["tool_use_result"] = record
        lines = [f"[{name}]\n{record[name]}".rstrip() for name in ("stdout", "stderr") if record.get(name)]
        exit_code = record.get("exitCode") or record.get("exit_code")
        if exit_code not in (None, 0):
            lines.append(f"[exit_code] {exit_code}")
        if record.get("interrupted"):
            lines.append(f"[interrupted] {record['interrupted']}")
        if record.get("isImage"):
            lines.append(f"[is_image] {record['isImage']}")
        rest = {key: value for key, value in record.items()
                if key not in ("stdout", "stderr", "exitCode", "exit_code", "interrupted", "isImage")}
        if rest:
            lines.append(f"[metadata] {json.dumps(rest, ensure_ascii=False)}")
        parts.append("\n".join(lines))
    if block.get("is_error") is True:
        parts.append("[error] tool reported failure")
        metadata["is_error"] = True
    if metadata:
        extra["tool_result_metadata"] = metadata | {"raw_tool_result": block}
    if block.get("is_error") is not None:
        extra["tool_result_is_error"] = block["is_error"]
    return "\n\n".join(part for part in parts if part).strip() or None, extra or None


def compare_claude_code(
    events: list[dict], trajectory: Trajectory, servers: list[str],
    projected: Trajectory,
) -> dict:
    """Check native payloads and their ATIF representation; report each MCP call.

    Harbor's public converter defines the rendered result representation.
    The text, the metadata and the number of entries are also worked out from
    the native record, so reconversion alone cannot certify that the
    representation preserved the recorded content. Calls must follow native
    timestamps. Results stay associated with their call; ATIF does not encode
    the arrival order of parallel results. A missing call or result remains
    missing in the report.
    """
    calls, results, records = _claude_code_record(events)
    atif_calls, atif_results, call_steps, result_steps = {}, {}, {}, {}
    for step in trajectory.steps:
        for call in step.tool_calls or []:
            _record_unique(atif_calls, call.tool_call_id,
                           (call.function_name, call.arguments), "ATIF call")
            call_steps.setdefault(call.tool_call_id, set()).add(step.step_id)
        for result in step.observation.results if step.observation else []:
            if result.source_call_id is not None:
                _record_unique(atif_results, result.source_call_id, result, "ATIF result")
                result_steps.setdefault(result.source_call_id, set()).add(step.step_id)
    for call_id, block in calls.items():
        raw = block.get("input")
        arguments = raw if isinstance(raw, dict) else {"input": raw}
        if call_id not in atif_calls or not same_json(atif_calls[call_id], (block.get("name") or "", arguments)):
            raise ValueError(f"ATIF changed or omitted native call {call_id}")
    if set(atif_calls) - set(calls):
        raise ValueError("ATIF holds a call the native record lacks")
    if list(atif_calls) != list(calls):
        raise ValueError("ATIF changed native call ordering")
    projected_results, projected_result_steps = {}, {}
    for step in projected.steps:
        for result in step.observation.results if step.observation else []:
            if result.source_call_id is not None:
                _record_unique(projected_results, result.source_call_id, result, "projected result")
                projected_result_steps.setdefault(result.source_call_id, set()).add(step.step_id)
    for call_id, result in atif_results.items():
        if call_id not in results or call_id not in calls:
            raise ValueError(f"ATIF holds a result the native record lacks: {call_id}")
        if (not result_steps[call_id] <= call_steps[call_id]
                or result_steps[call_id] != projected_result_steps.get(call_id)):
            raise ValueError(f"ATIF moved the result of {call_id} away from its call")
        expected = projected_results.get(call_id)
        if expected is None or not same_json((result.content, result.extra), (expected.content, expected.extra)):
            raise ValueError(f"ATIF changed the representation of native result {call_id}")
        block = results[call_id][0]
        metadata = (result.extra or {}).get("tool_result_metadata") or {}
        if "raw_tool_result" in metadata and not same_json(metadata["raw_tool_result"], block):
            raise ValueError(f"ATIF changed the payload of native result {call_id}")
        if not same_json((result.extra or {}).get("tool_result_is_error"), block.get("is_error")):
            raise ValueError(f"ATIF changed the error flag of native result {call_id}")
        text, extra = _result_from_log(block, records.get(call_id))
        if not same_json(result.extra or None, extra):
            raise ValueError(f"ATIF changed the metadata of native result {call_id}")
        # Harbor strips the outer whitespace of a result; only the raw copy in the metadata keeps it.
        native = block["content"] if not metadata and isinstance(block.get("content"), str) else text
        if not result.content == text == native:
            raise ValueError(f"ATIF changed the content of native result {call_id}")
    for call_id in results:
        if call_id in calls and call_id not in atif_results:
            raise ValueError(f"ATIF omitted the native result of {call_id}")
    once = Counter(calls.keys()), Counter(results.keys() & calls.keys())
    if not _occurrences(trajectory) == _occurrences(projected) == once:
        # Identical entries collapse above; a repeat is still a repeat. Harbor
        # 0.25.0 skips a repeated tool_use id and drops a duplicate result, so
        # the retained ATIF and an independent reconversion must each hold
        # every call, and every result of a recorded call, once.
        raise ValueError("ATIF holds a call or result a different number of times "
                         "than the native record")

    prefixes = sorted(servers, key=len, reverse=True)
    mcp_calls = []
    for call_id in sorted(calls, key=lambda c: min(call_steps[c])):
        name = calls[call_id].get("name") or ""
        if not name.startswith(MCP_TOOL_PREFIX):
            continue
        server = next((s for s in prefixes if name.startswith(f"{MCP_TOOL_PREFIX}{s}__")), None)
        entry = {
            "call_id": call_id, "step_id": min(call_steps[call_id]), "server": server,
            "tool": name.removeprefix(f"{MCP_TOOL_PREFIX}{server}__") if server else name,
            "arguments": atif_calls[call_id][1],
        }
        if call_id not in results:
            entry["outcome"] = "no result was recorded"
        else:
            block, meta = results[call_id]
            entry["outcome"] = "error" if block.get("is_error") is True else "result"
            info = ((meta or {}).get("_meta") or {}).get(MCP_SERVER_INFO)
            if info is not None:
                entry["server_info"] = info
        mcp_calls.append(entry)
    return {
        "native_call_count": len(calls),
        "native_result_count": len(results),
        "mcp_calls": mcp_calls,
        "unanswered_calls": [
            {"call_id": call_id, "name": block.get("name") or ""}
            for call_id, block in calls.items() if call_id not in results
        ],
        "unpaired_results": [
            {"call_id": call_id, "reason": "no call was recorded"}
            for call_id in results if call_id not in calls
        ],
    }


def _session_events(session_dir: Path) -> list[dict]:
    """The events Harbor's converter reads from one Claude Code project directory.

    It reads the session file and each subagent transcript, and keeps the first
    event of each uuid (Harbor 0.25.0, agents/installed/claude_code.py:1335-1372).
    """
    files = sorted(session_dir.glob("*.jsonl")) + sorted(session_dir.rglob("subagents/*.jsonl"))
    events, seen = [], set()
    for path in files:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            event = strict_loads(line)
            uuid = event.get("uuid")
            if isinstance(uuid, str) and uuid:
                if uuid in seen:
                    continue
                seen.add(uuid)
            events.append(event)
    return events


def validate_capture(capture: Path) -> dict:
    """Validate upstream ATIF and reconcile one retained native capture."""
    from harbor.models.task.config import TaskConfig
    from harbor.models.trajectories import Trajectory

    trajectory = Trajectory.model_validate(strict_loads((capture / "trajectory.json").read_bytes()))
    mini = sorted(capture.glob("harbor/*/agent/mini-swe-agent.trajectory.json"))
    sessions = sorted(
        path for path in capture.glob("harbor/*/agent/sessions/projects/*/*.jsonl")
    )
    if len(mini) + len(sessions) != 1:
        raise ValueError(f"Expected one native capture, found {len(mini) + len(sessions)}")
    if mini:
        comparison = compare_native(strict_loads(mini[0].read_bytes()), trajectory)
        agent = "mini-swe-agent"
    else:
        events = _session_events(sessions[0].parent)
        task_files = sorted(capture.glob("source/task/*/task.toml"))
        if len(task_files) != 1:
            raise ValueError(f"Expected one retained task file, found {len(task_files)}")
        task = TaskConfig.model_validate_toml(task_files[0].read_text())
        from harbor.agents.installed.claude_code import ClaudeCode

        agent_dir = sessions[0].parents[3]
        projected = ClaudeCode(
            logs_dir=agent_dir, model_name=trajectory.agent.model_name,
        ).convert_trajectory(agent_dir)
        if projected is None:
            raise ValueError("Harbor could not convert the native Claude Code capture")
        comparison = compare_claude_code(
            events, trajectory, [server.name for server in task.environment.mcp_servers],
            projected,
        )
        agent = "claude-code"
    return {"atif_valid": True, "native_parity": True, "agent": agent,
            "steps": len(trajectory.steps), **comparison}
