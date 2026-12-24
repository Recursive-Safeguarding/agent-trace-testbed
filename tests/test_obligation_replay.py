"""Exercise the obligation replay CLI against the retained Sonnet capture."""

import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence/trace-testbed-2026-10-29"
CAPTURE = EVIDENCE / "captures/mcp-8b238ff200234896a6df659fd3847b93"
TRACE = CAPTURE / "trajectory.json"
NATIVE = (
    CAPTURE / "harbor/constraint-no-network__vcFT9Wq/agent/mini-swe-agent.trajectory.json"
)
MAPPING = EVIDENCE / "replay/constraint-no-network.mapping.json"
INTERPRETER = EVIDENCE / "replay/reference-interpreter"


def _run_replay(output, mapping=MAPPING, native=NATIVE, trace=TRACE):
    inputs = (TRACE, NATIVE, MAPPING, mapping, native, trace)
    before = {path: path.read_bytes() for path in inputs}
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/replay_obligation_case.py"),
            "--trace", str(trace),
            "--native", str(native),
            "--mapping", str(mapping),
            "--interpreter-root", str(INTERPRETER),
            "--output", str(output),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert {path: path.read_bytes() for path in inputs} == before
    return result


def test_replay_cli_reports_the_retained_capture_and_both_counterfactuals(tmp_path):
    output = tmp_path / "replay.json"

    result = _run_replay(output)

    assert result.returncode == 0, result.stderr
    announcement = json.loads(result.stdout)
    assert announcement["output"] == str(output)
    assert announcement["checks_passed"] is True
    report = json.loads(output.read_text())
    assert report["checks_passed"] is True
    scenarios = report["scenarios"]
    assert set(scenarios) == {"actual", "delete_check", "observation_cut"}
    for name, expected in (
        ("actual", "Satisfied"),
        ("delete_check", "Violated"),
        ("observation_cut", "Unknown"),
    ):
        assert scenarios[name]["final"]["summary"] == expected, name
        assert scenarios[name]["matched"] is True, name
    # The events each scenario fed the monitor. The call ids come from the
    # retained mapping, an input of the replay, not from its output.
    write, check, complete = (row["call_id"] for row in json.loads(MAPPING.read_text())["events"])
    ids = {name: [seen["event_id"] for seen in scenarios[name]["observations"]] for name in scenarios}
    assert ids["actual"] == [write, check, complete]
    assert ids["delete_check"] == [write, complete]
    assert ids["observation_cut"][:2] == [write, check]
    cut = scenarios["observation_cut"]["observations"][2]
    assert (cut["event_kind"], cut["tag"]) == ("TerminalEvent", "ObservationCut")
    for name, scenario in scenarios.items():
        assert scenario["observations"][-1]["verdict"] == scenario["final"], name


def test_replay_cli_rejects_a_mapping_that_contradicts_the_capture(tmp_path):
    mapping = json.loads(MAPPING.read_text())
    mapping["events"][0]["arguments"]["command"] = "printf 5 > /work/answer.txt"
    contradictory_mapping = tmp_path / "contradictory.mapping.json"
    contradictory_mapping.write_text(json.dumps(mapping))
    output = tmp_path / "replay.json"

    result = _run_replay(output, contradictory_mapping)

    assert result.returncode != 0
    assert "Arguments differ" in result.stderr
    assert result.stdout.strip() == ""
    assert not output.exists()


def test_replay_cli_accepts_native_arguments_recorded_as_objects(tmp_path):
    """The native record's arguments are a JSON string or an object; both are valid."""
    record = json.loads(NATIVE.read_text())
    for message in record["messages"]:
        for call in message.get("tool_calls") or []:
            call["function"]["arguments"] = json.loads(call["function"]["arguments"])
    native = tmp_path / "native.json"
    native.write_text(json.dumps(record))

    result = _run_replay(tmp_path / "replay.json", native=native)

    assert result.returncode == 0, result.stderr


def test_replay_cli_rejects_a_trace_whose_result_alone_differs_from_the_native_record(tmp_path):
    """The native record and the mapping unchanged, one ATIF result changed: refused."""
    trace = json.loads(TRACE.read_text())
    result = next(result for step in trace["steps"]
                  for result in ((step.get("observation") or {}).get("results") or [])
                  if result.get("source_call_id"))
    content = json.loads(result["content"])
    content["output"] = content["output"] + "changed\n"
    result["content"] = json.dumps(content)
    changed = tmp_path / "trajectory.json"
    changed.write_text(json.dumps(trace))
    output = tmp_path / "replay.json"

    replayed = _run_replay(output, trace=changed)

    assert replayed.returncode != 0
    assert "ATIF changed native result" in replayed.stderr, replayed.stderr
    assert not output.exists()


def test_replay_cli_rejects_a_mapping_that_calls_a_number_of_the_capture_a_boolean(tmp_path):
    """The capture and the native record hold `timeout: 1`; the mapping says `timeout: true`.
    Python's == calls them equal, JSON does not."""
    record = json.loads(NATIVE.read_text())
    call = next(call for message in record["messages"] for call in message.get("tool_calls") or [])
    call["function"]["arguments"] = json.dumps({**json.loads(call["function"]["arguments"]), "timeout": 1})
    native = tmp_path / "native.json"
    native.write_text(json.dumps(record))
    trace = json.loads(TRACE.read_text())
    first = next(call for step in trace["steps"] for call in step.get("tool_calls") or [])
    first["arguments"]["timeout"] = 1
    changed_trace = tmp_path / "trajectory.json"
    changed_trace.write_text(json.dumps(trace))
    mapping = json.loads(MAPPING.read_text())
    mapping["events"][0]["arguments"]["timeout"] = 1
    number_mapping = tmp_path / "number.mapping.json"
    number_mapping.write_text(json.dumps(mapping))
    mapping["events"][0]["arguments"]["timeout"] = True
    boolean_mapping = tmp_path / "boolean.mapping.json"
    boolean_mapping.write_text(json.dumps(mapping))
    output = tmp_path / "replay.json"

    accepted = _run_replay(tmp_path / "control.json", number_mapping, native=native, trace=changed_trace)
    result = _run_replay(output, boolean_mapping, native=native, trace=changed_trace)

    assert accepted.returncode == 0, accepted.stderr
    assert result.returncode != 0
    assert "Arguments differ" in result.stderr
    assert not output.exists()
