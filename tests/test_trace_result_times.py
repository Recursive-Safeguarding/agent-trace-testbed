"""Replay the full saved December Claude Code cohort, plus deliberately altered copies."""

import json
from pathlib import Path

import pytest

from scripts.trace_result_times import _logged, _order, _stamp, _time_slots, read_times

ROOT = Path(__file__).resolve().parents[1]
SAVED = ROOT / "evidence/trace-testbed-2026-10-29/capture-campaign-2026-12-04"
ROWS = json.loads((ROOT / "campaigns/capture-current-models/plan.json").read_text())[
    "rows"
]
CLAUDE = {r["row_id"]: SAVED / r["run_id"] for r in ROWS if r["agent"] == "claude-code"}


def test_saved_result_times():
    skipped, multiple = [], {}
    count = steps = 0
    for label, folder in CLAUDE.items():
        if not (folder / "trajectory.json").exists():
            skipped.append(label)
            continue
        report = read_times(folder)
        assert report["run_id"] == folder.name
        for step in report["steps"]:
            steps += 1
            entries = step["results"]
            count += len(entries)
            assert all(item["recorded_utc"] for item in entries)
            if len(entries) > 1:
                multiple[label, step["step_id"]] = step["list_vs_log_time"]
                if label == "P040":
                    assert [
                        (item["native_line"], item["recorded_utc"]) for item in entries
                    ] == [
                        (41, "2026-12-04T12:04:24.825Z"),
                        (40, "2026-12-04T12:04:24.822Z"),
                    ]
    assert skipped == ["C028"] and len(CLAUDE) == 74
    assert (count, steps) == (236, 232)
    assert multiple == {
        ("C009", 3): "same",
        ("C010", 3): "same",
        ("P019", 3): "same",
        ("P040", 3): "different",
    }


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("identity", "session or capture identity mismatch"),
        ("type", "score and trace disagree"),
        ("content", "ATIF changed the representation of native result"),
        ("duplicate", "missing or ambiguous native tool result ID"),
        ("missing", "ATIF holds a result the native record lacks"),
        ("moved", "session or capture identity mismatch"),
        ("reordered", "saved trajectory differs from pinned conversion"),
        ("cross_session", "wrong native session or sidechain"),
        ("sidechain", "wrong native session or sidechain"),
    ],
)
def test_changed_copies_are_rejected(tmp_path, change, reason):
    source = CLAUDE["P040"]
    folder = tmp_path / source.name
    (session,) = source.glob("harbor/*/agent/sessions/projects/*/*.jsonl")
    copy = folder / session.relative_to(source)
    copy.parent.mkdir(parents=True)
    (copy.parents[3] / "claude-code.txt").write_bytes(
        (session.parents[3] / "claude-code.txt").read_bytes()
    )
    lines = session.read_text().splitlines()
    score = json.loads((source / "score.json").read_text())
    trace = json.loads((source / "trajectory.json").read_text())
    if change == "type":
        trace["steps"][2]["step_id"] = "3"
    if change == "identity":
        score["trace_id"] = "other"
    if change == "content":
        trace["steps"][2]["observation"]["results"][0]["content"] = "changed"
        score["trace"] = trace
    if change == "duplicate":
        lines.append(lines[39])
    if change == "missing":
        lines.pop(39)
    if change == "reordered":
        trace["steps"][2]["observation"]["results"].reverse()
        score["trace"] = trace
    if change in {"cross_session", "sidechain"}:
        event = json.loads(lines[39])
        if change == "cross_session":
            event["sessionId"] = "different"
        else:
            event["isSidechain"] = True
        lines[39] = json.dumps(event)
    if change == "moved":
        copy = copy.with_name("wrong.jsonl")
    copy.write_text("\n".join(lines) + "\n")
    (folder / "score.json").write_text(json.dumps(score))
    (folder / "trajectory.json").write_text(json.dumps(trace))
    with pytest.raises(ValueError, match=reason):
        read_times(folder)


@pytest.mark.parametrize(
    "stamp", [None, "", "2026-13-04T12:04:24.123Z", "2026-12-04T12:04:24Z", 10]
)
def test_invalid_precision_is_unknown(stamp):
    assert _stamp(stamp) is None
    assert _order([{"recorded_utc": _stamp(stamp)}]) == "unknown"


def test_tied_timestamps_remain_unordered():
    stamp = "2026-12-04T12:04:24.822Z"
    assert _order([{"recorded_utc": stamp}] * 2) == "unknown"
    assert _time_slots([{"recorded_utc": stamp}] * 2) is None
    assert _time_slots([{"recorded_utc": None}]) is None
    assert _logged([(8, {"type": "assistant", "message": {}})]) == {}


def test_p040_timestamp_order_against_native_ids():
    folder = CLAUDE["P040"]
    (session,) = folder.glob("harbor/*/agent/sessions/projects/*/*.jsonl")
    pair = [json.loads(line) for line in session.read_text().splitlines()[39:41]]
    assert pair[0]["timestamp"] < pair[1]["timestamp"]
    expected = [e["message"]["content"][0]["tool_use_id"] for e in pair]
    step = next(s for s in read_times(folder)["steps"] if s["step_id"] == 3)
    by_slot = {r["slot"]: r["source_call_id"] for r in step["results"]}
    # A reader taking the converter's result list as a timeline gets this wrong.
    assert list(by_slot.values()) == expected[::-1]
    assert [by_slot[i] for i in step["slots_by_log_time"]] == expected
