"""Read a separate view of logged result times for a saved single-session Claude Code capture.

Use python -m scripts.trace_result_times PATH from the repository root. This tool reads
one native session and the two saved ATIF representations. It never edits any of them.
The extra checks require the pinned converter and a single main session. Inputs are
trusted campaign files.
Times describe event records only. They cannot establish when tools finished.
"""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from datetime import datetime
from pathlib import Path

from harbor.agents.installed.claude_code import ClaudeCode
from harbor.models.trajectories import Trajectory

from mcp_adapter.capture_census import strict_loads
from mcp_adapter.capture_validation import compare_claude_code, same_json


def _stamp(value: object) -> str | None:
    """Accept the native UTC millisecond format only. Never invent order within a tick."""
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z", value
    ):
        return None
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return None
    return value


def _logged(events: list[tuple[int, dict]]) -> dict[str, tuple[int, str | None]]:
    index = {}
    for line, event in events:
        if event.get("type") != "user":
            continue
        blocks = (event.get("message") or {}).get("content")
        for block in blocks if isinstance(blocks, list) else []:
            if not isinstance(block, dict) or block.get("type") != "tool_result":
                continue
            key = block.get("tool_use_id")
            if not key or key in index:
                raise ValueError("missing or ambiguous native tool result ID")
            index[key] = (line, _stamp(event.get("timestamp")))
    return index


def _order(items: list[dict]) -> str:
    if any(item["recorded_utc"] is None for item in items):
        return "unknown"
    stamps = [item["recorded_utc"] for item in items]
    if len(stamps) < 2:
        return "single"
    if len(set(stamps)) != len(stamps):
        return "unknown"
    return "same" if sorted(stamps) == stamps else "different"


def _time_slots(items: list[dict]) -> list[int] | None:
    """Return one-based ATIF positions in timestamp order, or abstain on ties or gaps."""
    if _order(items) == "unknown":
        return None
    return [r["slot"] for r in sorted(items, key=lambda r: r["recorded_utc"])]


def read_times(capture: Path) -> dict:
    """Join by source_call_id after checking payloads. List entries stay in ATIF order."""
    sessions = list(capture.glob("harbor/*/agent/sessions/projects/*/*.jsonl"))
    if (
        len(sessions) != 1
        or list(capture.glob("harbor/*/agent/sessions/**/*.jsonl")) != sessions
    ):
        raise ValueError("expected one native session and no subagents")
    path = sessions[0]
    session = path.read_bytes()
    console = (path.parents[3] / "claude-code.txt").read_bytes()
    saved = (capture / "trajectory.json").read_bytes()
    score = (capture / "score.json").read_bytes()
    original = strict_loads(saved)
    trace = Trajectory.model_validate(original)
    report = strict_loads(score)
    if trace.session_id != path.stem or report["trace_id"] != capture.name:
        raise ValueError("session or capture identity mismatch")
    if not same_json(report["trace"], original):
        raise ValueError("score and trace disagree")
    events = [
        (n, strict_loads(line))
        for n, line in enumerate(session.splitlines(), 1)
        if line.strip()
    ]
    for _, event in events:
        if event.get("type") in {"assistant", "user"} and (
            event.get("sessionId") != path.stem or event.get("isSidechain") is not False
        ):
            raise ValueError("wrong native session or sidechain")
    index = _logged(events)
    # Reconvert the same bytes in temporary storage. No changes to source or result.extra.
    with tempfile.TemporaryDirectory() as folder:
        agent = Path(folder)
        copy = agent / "sessions/projects" / path.parent.name / path.name
        copy.parent.mkdir(parents=True)
        copy.write_bytes(session)
        (agent / "claude-code.txt").write_bytes(console)
        repeat = ClaudeCode(
            logs_dir=agent, model_name=trace.agent.model_name
        ).convert_trajectory(agent)
    if repeat is None:
        raise ValueError("session did not convert")
    compare_claude_code([event for _, event in events], trace, ["filesystem"], repeat)
    # The registered comparator permits permutations of results within a step.
    # A separate view of converter order requires exact agreement, including position.
    if not same_json(original, repeat.model_dump(mode="json")):
        raise ValueError("saved trajectory differs from pinned conversion")
    steps = []
    for step in trace.steps:
        if not step.observation:
            continue
        items = []
        for slot, result in enumerate(step.observation.results, 1):
            key = result.source_call_id
            if key is None:  # feedback without a tool call
                continue
            if key not in index:
                raise ValueError("unmatched or repeated ATIF result")
            line, stamp = index.pop(key)
            items.append(
                {
                    "source_call_id": key,
                    "slot": slot,
                    "native_line": line,
                    "recorded_utc": stamp,
                }
            )
        if items:
            steps.append(
                {
                    "step_id": step.step_id,
                    "list_vs_log_time": _order(items),
                    "slots_by_log_time": _time_slots(items),
                    "results": items,
                }
            )
    if index:
        raise ValueError("unmatched native result")
    return {"run_id": capture.name, "steps": steps}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    print(json.dumps(read_times(parser.parse_args().capture), indent=2))
