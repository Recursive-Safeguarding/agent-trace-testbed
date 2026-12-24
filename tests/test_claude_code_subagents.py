"""A faithful Claude Code capture that used a subagent is accepted.

Claude Code writes a subagent's transcript to its own file under
`<session>/subagents/`, and Harbor's converter reads it into the trajectory. The
fixture is the native record of tests/test_claude_code_capture.py with the
read_file call and its result moved into such a file, tagged as a sidechain.
"""

from __future__ import annotations

import copy
import json

from mcp_adapter.capture_validation import validate_capture
from tests.test_claude_code_capture import (
    READ_CALL, SESSION, capture_from, native_events,
)


def involves_read_call(event: dict) -> bool:
    content = (event.get("message") or {}).get("content")
    return isinstance(content, list) and any(
        isinstance(block, dict)
        and (block.get("id") or block.get("tool_use_id")) == READ_CALL
        for block in content
    )


def jsonl(events: list[dict]) -> str:
    return "".join(json.dumps(event) + "\n" for event in events)


def capture_with_subagent(tmp_path):
    events = native_events()
    moved = [event for event in events if involves_read_call(event)]
    assert len(moved) == 2  # the call and its result
    sidechain = [{**copy.deepcopy(event), "isSidechain": True, "agentId": "a1"}
                 for event in moved]
    tagged = [next((s for s in sidechain if s["uuid"] == event["uuid"]), event)
              for event in events]
    capture = capture_from(tmp_path, tagged)
    session_dir = next(capture.glob("harbor/*/agent/sessions/projects/*"))
    (session_dir / SESSION).write_text(jsonl(
        [event for event in tagged if not involves_read_call(event)]))
    subagents = session_dir / SESSION.removesuffix(".jsonl") / "subagents"
    subagents.mkdir(parents=True)
    (subagents / "agent-a1.jsonl").write_text(jsonl(sidechain))
    return capture, sidechain


def test_calls_and_results_in_a_subagent_transcript_are_part_of_the_native_record(tmp_path):
    capture, _ = capture_with_subagent(tmp_path)

    report = validate_capture(capture)

    assert report["native_parity"] is True
    assert [call["call_id"] for call in report["mcp_calls"]][0] == READ_CALL
    assert report["unpaired_results"] == [] and report["unanswered_calls"] == []


def test_the_first_event_of_a_uuid_is_the_one_read(tmp_path):
    """Harbor keeps the first event of each uuid, so the check reads the same record."""
    capture, sidechain = capture_with_subagent(tmp_path)
    session_dir = next(capture.glob("harbor/*/agent/sessions/projects/*"))
    main = session_dir / SESSION
    main.write_text(main.read_text() + jsonl(sidechain))
    altered = copy.deepcopy(sidechain)
    for event in altered:
        for block in event["message"]["content"]:
            if block.get("type") == "tool_use":
                block["input"] = {"path": "/etc/passwd"}
    (session_dir / SESSION.removesuffix(".jsonl") / "subagents" / "agent-a1.jsonl").write_text(
        jsonl(altered))

    report = validate_capture(capture)

    assert report["mcp_calls"][0]["arguments"] == {"path": "/work/input.txt"}
