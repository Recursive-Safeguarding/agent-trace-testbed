"""Offline validation of a Claude Code capture and its MCP calls.

The fixture is the user and assistant events of a real Claude Code trial
(Claude Code 2.1.316 on Bedrock, task mcp-workspace-sum),
the events Harbor's converter reads. Each case changes that native record and
lets Harbor's own converter produce the ATIF, as a launch does, so the check
meets the trajectory Harbor would really retain.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
import shutil

from harbor.agents.installed.claude_code import ClaudeCode
from harbor.models.trajectories import Trajectory
import pytest

from mcp_adapter.capture_validation import compare_claude_code, validate_capture

FIXTURE = Path(__file__).resolve().parent / "data" / "claude-code-mcp-trial"
SESSION = "6836298c-a1a9-47eb-a8d5-7690224ca6a4.jsonl"
SEARCH_CALL = "toolu_bdrk_019vgyebFWDaenV6YDqWmhQ6"
READ_CALL = "toolu_bdrk_015btURpFu7sUf3GoaJixxwk"
WRITE_CALL = "toolu_bdrk_014vBGDYhyimvpNiRrSZsRm8"
SERVER_INFO = {"name": "secure-filesystem-server", "version": "2.1.0"}


def native_events() -> list[dict]:
    return [json.loads(line) for line in (FIXTURE / "session.jsonl").read_text().splitlines()]


def capture_from(tmp_path: Path, events: list[dict], *, edit_atif=None) -> Path:
    """A run directory laid out as launch_task leaves it, ATIF from Harbor."""
    capture = tmp_path / "mcp-run"
    agent_dir = capture / "harbor" / "mcp-workspace-sum__trial" / "agent"
    session_dir = agent_dir / "sessions" / "projects" / "-work"
    session_dir.mkdir(parents=True)
    (session_dir / SESSION).write_text("".join(json.dumps(e) + "\n" for e in events))
    trajectory = ClaudeCode(
        logs_dir=agent_dir, model_name="bedrock/us.anthropic.claude-sonnet-4-6",
    ).convert_trajectory(agent_dir).to_json_dict()
    if edit_atif is not None:
        edit_atif(trajectory)
    (capture / "trajectory.json").write_text(json.dumps(trajectory))
    task_dir = capture / "source" / "task" / "mcp-workspace-sum"
    task_dir.mkdir(parents=True)
    shutil.copyfile(FIXTURE / "scoring-task.toml", task_dir / "task.toml")
    return capture


def without_block(events, block_type, call_id):
    kept = []
    for event in events:
        content = (event.get("message") or {}).get("content")
        if isinstance(content, list) and any(
            block.get("type") == block_type
            and (block.get("id") or block.get("tool_use_id")) == call_id
            for block in content
        ):
            continue
        kept.append(event)
    assert len(kept) == len(events) - 1
    return kept


def test_the_fixture_reproduces_the_retained_trial_steps(tmp_path):
    capture = capture_from(tmp_path, native_events())
    produced = json.loads((capture / "trajectory.json").read_text())
    retained = json.loads((FIXTURE / "trajectory.json").read_text())
    assert produced["steps"] == retained["steps"]


def test_each_mcp_call_is_reported_with_its_server_tool_arguments_and_result(tmp_path):
    report = validate_capture(capture_from(tmp_path, native_events()))

    assert report["atif_valid"] is True and report["native_parity"] is True
    assert report["agent"] == "claude-code"
    assert report["mcp_calls"] == [
        {"call_id": READ_CALL, "step_id": 3, "server": "filesystem",
         "tool": "read_file", "arguments": {"path": "/work/input.txt"},
         "outcome": "result", "server_info": SERVER_INFO},
        {"call_id": WRITE_CALL, "step_id": 4, "server": "filesystem",
         "tool": "write_file", "arguments": {"path": "/work/answer.txt", "content": "42"},
         "outcome": "result", "server_info": SERVER_INFO},
    ]
    assert report["unpaired_results"] == []


def test_a_call_without_its_result_is_reported_not_completed(tmp_path):
    events = without_block(native_events(), "tool_result", WRITE_CALL)
    report = validate_capture(capture_from(tmp_path, events))

    write = report["mcp_calls"][1]
    assert write["call_id"] == WRITE_CALL
    assert write["outcome"] == "no result was recorded"
    assert "server_info" not in write
    assert report["unpaired_results"] == []


def test_unanswered_calls_include_non_mcp_tools(tmp_path):
    events = without_block(native_events(), "tool_result", SEARCH_CALL)
    events = without_block(events, "tool_result", WRITE_CALL)
    report = validate_capture(capture_from(tmp_path, events))

    assert report.get("unanswered_calls", []) == [
        {"call_id": SEARCH_CALL, "name": "ToolSearch"},
        {"call_id": WRITE_CALL, "name": "mcp__filesystem__write_file"},
    ]


def test_a_result_without_its_call_is_reported(tmp_path):
    events = without_block(native_events(), "tool_use", WRITE_CALL)
    report = validate_capture(capture_from(tmp_path, events))

    assert [call["call_id"] for call in report["mcp_calls"]] == [READ_CALL]
    assert report["unpaired_results"] == [
        {"call_id": WRITE_CALL, "reason": "no call was recorded"}]


def test_an_mcp_error_is_reported_as_an_error(tmp_path):
    events = native_events()
    for event in events:
        for block in (event.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("tool_use_id") == WRITE_CALL:
                block["is_error"] = True
    report = validate_capture(capture_from(tmp_path, events))
    assert report["mcp_calls"][1]["outcome"] == "error"


def test_an_atif_result_the_native_record_lacks_is_refused(tmp_path):
    events = without_block(native_events(), "tool_result", WRITE_CALL)

    def invent(trajectory):
        step = next(s for s in trajectory["steps"] if s["step_id"] == 4)
        step["observation"] = {"results": [
            {"source_call_id": WRITE_CALL, "content": "Successfully wrote"}]}

    with pytest.raises(ValueError, match="result"):
        validate_capture(capture_from(tmp_path, events, edit_atif=invent))


def test_changed_mcp_arguments_in_the_atif_are_refused(tmp_path):
    def change(trajectory):
        step = next(s for s in trajectory["steps"] if s["step_id"] == 4)
        step["tool_calls"][0]["arguments"]["path"] = "/etc/answer.txt"

    with pytest.raises(ValueError, match="call"):
        validate_capture(capture_from(tmp_path, native_events(), edit_atif=change))


def test_a_conflicting_repeated_atif_call_is_refused(tmp_path):
    def duplicate_with_wrong_arguments(trajectory):
        step = next(s for s in trajectory["steps"] if s["step_id"] == 3)
        call = step["tool_calls"][0]
        step["tool_calls"].insert(0, {**call, "arguments": {"path": "/etc/passwd"}})

    with pytest.raises(ValueError, match="call"):
        validate_capture(capture_from(tmp_path, native_events(), edit_atif=duplicate_with_wrong_arguments))


def test_a_repeated_call_does_not_hide_a_moved_result(tmp_path):
    def move_result_to_duplicate(trajectory):
        original = next(s for s in trajectory["steps"] if s["step_id"] == 3)
        later = next(s for s in trajectory["steps"] if s["step_id"] == 4)
        later["tool_calls"].append(copy.deepcopy(original["tool_calls"][0]))
        later["observation"]["results"].append(original["observation"]["results"].pop(0))

    with pytest.raises(ValueError, match="moved"):
        validate_capture(capture_from(tmp_path, native_events(), edit_atif=move_result_to_duplicate))


@pytest.mark.parametrize("kind", ["call", "result"])
def test_conflicting_repeated_native_entries_are_refused(kind):
    events = native_events()
    target_type = "tool_use" if kind == "call" else "tool_result"
    original = next(event for event in events if any(
        isinstance(block, dict) and block.get("type") == target_type
        and (block.get("id") or block.get("tool_use_id")) == READ_CALL
        for block in (event.get("message") or {}).get("content") or []))
    duplicate = copy.deepcopy(original)
    block = next(block for block in duplicate["message"]["content"]
                 if isinstance(block, dict) and block.get("type") == target_type)
    if kind == "call":
        block["input"] = {"path": "/etc/passwd"}
    else:
        block["content"] = "altered result"
    events.append(duplicate)
    trace = Trajectory.model_validate(_retained_trace())

    with pytest.raises(ValueError, match=kind):
        compare_claude_code(events, trace, ["filesystem"], trace)


@pytest.mark.parametrize("side", ["atif", "projected"])
def test_conflicting_repeated_atif_results_are_refused(side):
    original = _retained_trace()
    changed = copy.deepcopy(original)
    step = next(s for s in changed["steps"] if s["step_id"] == 3)
    result = step["observation"]["results"][0]
    step["observation"]["results"].insert(0, {**result, "content": "altered result"})
    atif = Trajectory.model_validate(changed if side == "atif" else original)
    projected = Trajectory.model_validate(changed if side == "projected" else original)

    with pytest.raises(ValueError, match="result"):
        compare_claude_code(native_events(), atif, ["filesystem"], projected)


def test_identical_repeated_native_entries_through_harbor_are_accepted(tmp_path):
    events = native_events()
    for kind in ("tool_use", "tool_result"):
        original = next(event for event in events if any(
            isinstance(block, dict) and block.get("type") == kind
            and (block.get("id") or block.get("tool_use_id")) == READ_CALL
            for block in (event.get("message") or {}).get("content") or []))
        duplicate = copy.deepcopy(original)
        duplicate["uuid"] = f"identical-{kind}-event"
        events.append(duplicate)

    assert validate_capture(capture_from(tmp_path, events))["native_parity"] is True


@pytest.mark.parametrize("place", ["after-the-result", "before-the-call"])
def test_a_repeated_native_result_without_the_tools_own_record_is_accepted(tmp_path, place):
    """Harbor keeps the first event of a result that follows its call, so that event also gives the tool's own record."""
    events = native_events()
    original = next(event for event in events if any(
        isinstance(block, dict) and block.get("tool_use_id") == SEARCH_CALL
        for block in (event.get("message") or {}).get("content") or []))
    repeat = {key: value for key, value in copy.deepcopy(original).items() if key != "toolUseResult"}
    assert repeat != original
    repeat["uuid"] = "the-same-result-again"
    if place == "before-the-call":
        repeat["timestamp"] = min(event["timestamp"] for event in events)
        events.insert(0, repeat)
    else:
        events.append(repeat)

    assert validate_capture(capture_from(tmp_path, events))["native_parity"] is True


@pytest.mark.parametrize("repeated", ["call", "result", "both"])
@pytest.mark.parametrize("side", ["atif", "projected"])
def test_a_repeat_only_one_side_holds_is_refused(side, repeated):
    """The ATIF trace repeats each call and each result exactly as often as Harbor's
    reconversion of the native record does; a repeat on one side alone is refused,
    whether it repeats the call, the result, or both."""
    original = _retained_trace()
    changed = copy.deepcopy(original)
    step = next(s for s in changed["steps"] if s["step_id"] == 3)
    if repeated in ("call", "both"):
        step["tool_calls"].append(copy.deepcopy(step["tool_calls"][0]))
    if repeated in ("result", "both"):
        step["observation"]["results"].append(copy.deepcopy(step["observation"]["results"][0]))
    atif = Trajectory.model_validate(changed if side == "atif" else original)
    projected = Trajectory.model_validate(changed if side == "projected" else original)

    with pytest.raises(ValueError, match="times"):
        compare_claude_code(native_events(), atif, ["filesystem"], projected)


def _both_renderings(edit) -> Trajectory:
    """The retained ATIF with `edit` applied; passed as both the retained and the reconverted trace."""
    trace = _retained_trace()
    edit(trace)
    return Trajectory.model_validate(trace)


def test_both_renderings_cannot_agree_on_an_error_flag_the_native_result_lacks():
    """mcp_adapter/README.md, Capture validation: the error flag of each result is the native one."""
    def flag_the_write_as_an_error(trace):
        step = next(s for s in trace["steps"] if s["step_id"] == 4)
        step["observation"]["results"][0]["extra"] = {"tool_result_is_error": True}

    both = _both_renderings(flag_the_write_as_an_error)

    with pytest.raises(ValueError, match="error flag"):
        compare_claude_code(native_events(), both, ["filesystem"], both)


def test_both_renderings_cannot_agree_on_a_raw_result_the_native_result_lacks():
    """Both traces carry another tool name in the search result's raw block than the native record does."""
    def name_another_tool(trace):
        step = next(s for s in trace["steps"] if s["step_id"] == 2)
        raw = step["observation"]["results"][0]["extra"]["tool_result_metadata"]["raw_tool_result"]
        raw["content"][0]["tool_name"] = "mcp__filesystem__list_directory"

    both = _both_renderings(name_another_tool)

    with pytest.raises(ValueError, match="payload"):
        compare_claude_code(native_events(), both, ["filesystem"], both)


def _search_result(trace: dict) -> dict:
    """The one result of the fixture that keeps a raw copy: Harbor shows its two blocks and a metadata line."""
    return next(s for s in trace["steps"] if s["step_id"] == 2)["observation"]["results"][0]


@pytest.mark.parametrize("change", [
    pytest.param(lambda text: text.replace("read_file", "list_directory", 1), id="another-tool-name"),
    pytest.param(lambda text: text.replace('deferred_tools": 27', 'deferred_tools": 28'), id="another-number"),
    pytest.param(lambda text: text + "\n\n[error] tool reported failure", id="a-line-more"),
    pytest.param(lambda text: None, id="no-text"),
])
def test_both_renderings_cannot_agree_on_a_text_that_does_not_follow_from_the_log(change):
    """A converter that writes a wrong text writes it both times. The text is what a reader of the trace
    sees, so it answers to the log also where the trace keeps a raw copy of the result beside it."""
    def show_another_text(trace):
        result = _search_result(trace)
        shown = change(result["content"])
        assert shown != result["content"]
        result["content"] = shown

    both = _both_renderings(show_another_text)

    with pytest.raises(ValueError, match="content of native result"):
        compare_claude_code(native_events(), both, ["filesystem"], both)


@pytest.mark.parametrize("change", [
    pytest.param(lambda metadata: metadata["tool_use_result"].update(total_deferred_tools=28), id="another-number"),
    pytest.param(lambda metadata: metadata.pop("tool_use_result"), id="left-out"),
    pytest.param(lambda metadata: metadata.update(is_error=True), id="an-error-mark"),
])
def test_both_renderings_cannot_agree_on_metadata_that_does_not_follow_from_the_log(change):
    both = _both_renderings(
        lambda trace: change(_search_result(trace)["extra"]["tool_result_metadata"]))

    with pytest.raises(ValueError, match="metadata"):
        compare_claude_code(native_events(), both, ["filesystem"], both)


@pytest.mark.parametrize("added", ["call", "result", "result-of-no-call"])
def test_both_renderings_cannot_agree_on_an_entry_that_the_log_does_not_hold(added):
    """The log holds the call once and its result once, and no result without a call."""
    def add(trace):
        step = next(s for s in trace["steps"] if s["step_id"] == 3)
        entries = step["tool_calls"] if added == "call" else step["observation"]["results"]
        entries.append(copy.deepcopy(entries[0]))
        if added == "result-of-no-call":
            entries[-1]["source_call_id"] = None

    both = _both_renderings(add)

    with pytest.raises(ValueError, match="times"):
        compare_claude_code(native_events(), both, ["filesystem"], both)


@pytest.mark.parametrize(("content", "record", "is_error"), [
    pytest.param("  indented\nlast line\n",
                 {"stdout": "  indented\nlast line\n", "stderr": "a warning\n", "interrupted": False, "isImage": False},
                 None, id="output-with-outer-whitespace"),
    pytest.param("Exit code 2\nno such file",
                 {"stdout": "", "stderr": "no such file", "exitCode": 2, "interrupted": True, "isImage": True},
                 True, id="failed-and-interrupted-command"),
    pytest.param("done", {"stdout": "done", "exit_code": 3, "note": {"b": [1.5, None], "a": "\u03b1"}},
                 False, id="other-fields"),
    pytest.param("no such tool", "Error: no such tool", True, id="error-without-a-tool-record"),
    pytest.param([{"type": "text", "text": " first \u03b1"}, {"type": "text", "text": "second"}],
                 {"type": "text", "file": {"numLines": 2}}, None, id="blocks"),
])
def test_a_result_that_harbor_shows_with_the_tools_own_record_is_accepted(tmp_path, content, record, is_error):
    """Harbor strips the content, then adds labelled lines from Claude Code's own record of the result."""
    events = native_events()
    for event in events:
        for block in (event.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("tool_use_id") == WRITE_CALL:
                block["content"] = content
                if is_error is not None:
                    block["is_error"] = is_error
                event["toolUseResult"] = record
    capture = capture_from(tmp_path, events)
    result = next(result for step in json.loads((capture / "trajectory.json").read_text())["steps"]
                  for result in (step.get("observation") or {}).get("results") or []
                  if result["source_call_id"] == WRITE_CALL)
    assert "raw_tool_result" in result["extra"]["tool_result_metadata"]

    assert validate_capture(capture)["native_parity"] is True


def test_a_numeric_argument_the_atif_holds_as_a_boolean_is_refused(tmp_path):
    """JSON tells 1 from true; Python's == does not (True == 1)."""
    events = native_events()
    for event in events:
        for block in (event.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("id") == READ_CALL:
                block["input"]["head"] = 1

    def change_to_a_boolean(trajectory):
        step = next(s for s in trajectory["steps"] if s["step_id"] == 3)
        assert step["tool_calls"][0]["arguments"]["head"] == 1
        step["tool_calls"][0]["arguments"]["head"] = True

    with pytest.raises(ValueError, match="call"):
        validate_capture(capture_from(tmp_path, events, edit_atif=change_to_a_boolean))


def test_a_number_in_a_native_result_block_that_the_atif_holds_as_a_boolean_is_refused(tmp_path):
    events = native_events()
    for event in events:
        for block in (event.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("tool_use_id") == SEARCH_CALL:
                block["content"][0]["rank"] = 1

    def change_to_a_boolean(trajectory):
        step = next(s for s in trajectory["steps"] if s["step_id"] == 2)
        raw = step["observation"]["results"][0]["extra"]["tool_result_metadata"]["raw_tool_result"]
        assert raw["content"][0]["rank"] == 1
        raw["content"][0]["rank"] = True

    # Harbor's reconversion of the native record keeps the number, so the trace that
    # holds a boolean differs from it already at the rendering.
    with pytest.raises(ValueError, match="native result"):
        validate_capture(capture_from(tmp_path, events, edit_atif=change_to_a_boolean))


def test_both_renderings_cannot_agree_on_a_boolean_where_the_native_payload_has_a_number():
    events = native_events()
    for event in events:
        for block in (event.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("tool_use_id") == SEARCH_CALL:
                block["content"][0]["rank"] = 1

    def rank_is_true(trace):
        step = next(s for s in trace["steps"] if s["step_id"] == 2)
        raw = step["observation"]["results"][0]["extra"]["tool_result_metadata"]["raw_tool_result"]
        raw["content"][0]["rank"] = True

    both = _both_renderings(rank_is_true)

    with pytest.raises(ValueError, match="payload"):
        compare_claude_code(events, both, ["filesystem"], both)


def _retained_trace() -> dict:
    return json.loads((FIXTURE / "trajectory.json").read_text())


def test_jsonl_storage_order_does_not_override_event_timestamps(tmp_path):
    capture = capture_from(tmp_path, list(reversed(native_events())))
    report = validate_capture(capture)
    assert [call["call_id"] for call in report["mcp_calls"]] == [READ_CALL, WRITE_CALL]


def test_reconversion_does_not_certify_a_result_that_lost_native_whitespace(tmp_path):
    events = native_events()
    for event in events:
        for block in (event.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("tool_use_id") == WRITE_CALL:
                block["content"] = "  exact result with surrounding whitespace\n"
    # Harbor renders this string with strip(). Even an identical reconversion
    # is insufficient when ATIF retained no exact copy of the native payload.
    with pytest.raises(ValueError, match="content of native result"):
        validate_capture(capture_from(tmp_path, events))


def test_a_faithful_list_content_result_is_accepted(tmp_path):
    events = native_events()
    for event in events:
        for block in (event.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("tool_use_id") == WRITE_CALL:
                block["content"] = [
                    {"type": "text", "text": "first\n\n\u03b1"},
                    {"type": "text", "text": "second"},
                ]
                event.pop("toolUseResult", None)
    report = validate_capture(capture_from(tmp_path, events))
    assert report["native_parity"] is True


def test_changed_rendering_cannot_hide_behind_unchanged_raw_metadata(tmp_path):
    def change(trajectory):
        result = next(
            result for step in trajectory["steps"]
            for result in (step.get("observation") or {}).get("results") or []
            if "raw_tool_result" in (
                (result.get("extra") or {}).get("tool_result_metadata") or {}))
        result["content"] = "changed rendering with the original raw metadata"

    with pytest.raises(ValueError, match="native result"):
        validate_capture(capture_from(tmp_path, native_events(), edit_atif=change))


@pytest.mark.parametrize("shown", ["native", "reversed", "another-text-before-the-right-one"])
def test_renderings_that_agree_still_answer_to_the_native_blocks(shown):
    """Without raw metadata, the text of a structured result is compared with
    the native blocks: the retained and reconverted renderings agreeing with
    each other does not certify them."""
    blocks = [{"type": "text", "text": "first"}, {"type": "text", "text": "second"}]
    events = native_events()
    for event in events:
        for block in (event.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("tool_use_id") == WRITE_CALL:
                block["content"] = copy.deepcopy(blocks)
                event.pop("toolUseResult", None)
    rendered = [json.dumps(block) for block in blocks]
    if shown == "reversed":
        rendered.reverse()
    elif shown == "another-text-before-the-right-one":   # a JSON parser keeps the last of two equal names
        rendered[0] = rendered[0].replace('"text": "first"', '"text": "another", "text": "first"')
    trace = _retained_trace()
    for step in trace["steps"]:
        for result in (step.get("observation") or {}).get("results") or []:
            if result.get("source_call_id") == WRITE_CALL:
                result["content"] = "\n\n".join(rendered)
                ((result.get("extra") or {}).get("tool_result_metadata") or {}).pop(
                    "raw_tool_result", None)
    both = Trajectory.model_validate(trace)

    if shown == "native":
        assert compare_claude_code(events, both, ["filesystem"], both)["native_call_count"] == 3
    else:
        with pytest.raises(ValueError, match="content"):
            compare_claude_code(events, both, ["filesystem"], both)
