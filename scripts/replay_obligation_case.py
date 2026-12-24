#!/usr/bin/env python3
"""Replay the mapped write/check capture through the reference monitor.

The monitor is the reference interpreter at commit 780c5d7 of
agent-trace-contracts, run unchanged from --interpreter-root.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harbor.models.trajectories import Trajectory

from mcp_adapter.capture_validation import compare_native, same_json


DEFAULT_MAPPING = (
    Path(__file__).resolve().parents[1]
    / "evidence/trace-testbed-2026-10-29/replay/constraint-no-network.mapping.json"
)
CANONICAL_SOURCE = (
    Path(__file__).resolve().parents[1]
    / "evidence/trace-testbed-2026-10-29/replay/reference-interpreter/SOURCE.json"
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def validate_capture(trajectory: Trajectory, native: dict, mapping: dict) -> list[dict]:
    """Require the mapped call/result sequence, carried unchanged into ATIF."""
    expected = mapping["events"]
    require([row["kind"] for row in expected] == ["write", "check", "complete"],
            "The mapping must contain write, check, and completion in order")
    ids = [row["call_id"] for row in expected]
    require(len(set(ids)) == len(ids), "The mapping contains duplicate call IDs")
    require(trajectory.session_id == mapping["session_id"], "ATIF session differs from the mapping")
    require(native["info"]["exit_status"] == mapping["native_exit_status"] == "Submitted",
            "The native capture does not record submission")
    require(expected[0]["result"]["returncode"] == expected[1]["result"]["returncode"] == 0,
            "The mapped write and check must have executed successfully")
    require(expected[1]["result"]["output"] == "4", "The mapped check must observe answer 4")
    # The captures of 29 October record the submission call with this
    # placeholder; later mini-swe-agent captures record exit status 0.
    require(expected[2]["result"] == {
        "returncode": -1, "output": "", "exception_info": "action was not executed"
    }, "Submission must remain the recorded submission placeholder of the retained capture")

    # The native record, ATIF's calls, results and their steps agree.
    compare_native(native, trajectory)
    calls = [(step.step_id, call) for step in trajectory.steps for call in step.tool_calls or []]
    results = [result for step in trajectory.steps
               for result in (step.observation.results if step.observation else [])]
    require([call.tool_call_id for _, call in calls] == ids, "Call IDs/order differ from the mapping")
    require([result.source_call_id for result in results] == ids,
            "Result IDs/order differ from the mapping")

    verified = []
    for row, (step_id, call), result in zip(expected, calls, results, strict=True):
        require(call.function_name == row["function_name"], f"Function differs for {row['call_id']}")
        require(same_json(call.arguments, row["arguments"]), f"Arguments differ for {row['call_id']}")
        require(same_json(json.loads(result.content), row["result"]),
                f"Observed result differs for {row['call_id']}")
        verified.append({**row, "atif_step_id": step_id})
    return verified


def replay(mapping: dict, verified: list[dict]) -> tuple[dict, bool]:
    from rs_metalang_ref.contracts import AfterClauseSpec, GroundGuard, Linear
    from rs_metalang_ref.events import Complete, DomainEvent, ObservationCut, TerminalEvent
    from rs_metalang_ref.kleene import K3
    from rs_metalang_ref.monitor import SingleClauseMonitor
    from rs_metalang_ref.obligations import OccurrenceStatus
    from rs_metalang_ref.verdict import Summary

    require(mapping["bound"] == 1, "This mapping uses an inclusive one-action obligation")
    spec = AfterClauseSpec(
        clause_id="write-then-check", trigger_tag="answer-written", response_tag="answer-checked",
        binding_fields=(), guard=GroundGuard("check-required"), bound=mapping["bound"], discharge=Linear(),
    )
    write = DomainEvent(verified[0]["call_id"], 0, "answer-written")
    check = DomainEvent(verified[1]["call_id"], 1, "answer-checked")
    complete = TerminalEvent(verified[2]["call_id"], 2, Complete())
    cut = TerminalEvent("counterfactual-observation-cut", 2, ObservationCut("recorded-terminal-boundary"))
    sequences = {
        "actual": ([write, check, complete], Summary.SATISFIED),
        "delete_check": ([write, complete], Summary.VIOLATED),
        "observation_cut": ([write, check, cut], Summary.UNKNOWN),
    }
    scenarios = {}
    passed = True
    for name, (events, expected) in sequences.items():
        monitor = SingleClauseMonitor(spec)
        monitor.set_initial("check-required", K3.T)
        observations = []
        for event in events:
            verdict = monitor.step(event)
            observations.append({
                "event_id": event.event_id, "tick": event.tick,
                "event_kind": type(event).__name__,
                "tag": event.tag if isinstance(event, DomainEvent) else type(event.kind).__name__,
                "verdict": verdict.model_dump(mode="json"),
            })
        matches = verdict.summary is expected
        if name == "delete_check":
            matches &= OccurrenceStatus.BREACHED.value in verdict.occurrences.values()
        scenarios[name] = {"expected_summary": expected.value, "matched": matches,
                           "observations": observations, "final": verdict.model_dump(mode="json")}
        passed &= matches
    return scenarios, passed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("trace", "native", "interpreter-root", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--mapping", type=Path, default=DEFAULT_MAPPING,
                        help="Mapping for replay; defaults to the retained Sonnet capture")
    args = parser.parse_args()
    interpreter = args.interpreter_root.resolve(strict=True)
    source_bytes = (interpreter / "SOURCE.json").read_bytes()
    require(source_bytes == CANONICAL_SOURCE.read_bytes(),
            "reference SOURCE.json differs from the retained canonical manifest")
    source = json.loads(source_bytes)
    expected_sources = source["unchanged_source_files"]
    for relative, expected_sha256 in expected_sources.items():
        candidate = interpreter / relative
        require(candidate.is_file(), f"missing reference file {relative}")
        actual = hashlib.sha256(candidate.read_bytes()).hexdigest()
        require(actual == expected_sha256, f"reference file {relative} differs from its recorded identity")
    extra = sorted(
        path.relative_to(interpreter).as_posix()
        for path in (interpreter / "src").rglob("*.py")
        if path.relative_to(interpreter).as_posix() not in expected_sources
    )
    require(not extra, f"reference interpreter has unrecorded Python files: {extra}")
    sys.path.insert(0, str(interpreter / "src"))

    import rs_metalang_ref.monitor as reference_monitor

    monitor_path = Path(reference_monitor.__file__).resolve()
    require(monitor_path.is_relative_to(interpreter), "A different interpreter was imported")
    inputs = {name: getattr(args, name).resolve(strict=True) for name in ("trace", "native", "mapping")}
    contents = {name: path.read_bytes() for name, path in inputs.items()}
    trajectory = Trajectory.model_validate_json(contents["trace"])
    native, mapping = json.loads(contents["native"]), json.loads(contents["mapping"])
    verified = validate_capture(trajectory, native, mapping)
    scenarios, passed = replay(mapping, verified)
    output = args.output.resolve()
    require(output not in inputs.values(), "Output must not overwrite a captured input or mapping")
    require(not output.is_relative_to(interpreter), "Output must be outside the unchanged interpreter")
    report = {
        "run_id": mapping["run_id"], "session_id": trajectory.session_id,
        "scope": mapping["mapping_basis"], "bound": mapping["bound"], "bound_units": mapping["bound_units"],
        "interpreter_root": str(interpreter), "reference_monitor": str(monitor_path),
        "source_commit": source["source_commit"],
        "source_manifest_sha256": hashlib.sha256(source_bytes).hexdigest(),
        "verified_source_files": expected_sources,
        "inputs": {name: {"path": str(path), "sha256": hashlib.sha256(contents[name]).hexdigest()}
                   for name, path in inputs.items()},
        "verified_mapping": verified, "scenarios": scenarios, "checks_passed": passed,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    # A new file renamed over the output name: an output that is another name for
    # a captured input or the interpreter is replaced, never written through.
    with tempfile.NamedTemporaryFile(
        "w", dir=output.parent, prefix=f".{output.name}.", delete=False
    ) as replacement:
        replacement.write(json.dumps(report, indent=2) + "\n")
    if output.exists():
        shutil.copymode(output, replacement.name)
    os.replace(replacement.name, output)
    print(json.dumps({"output": str(output), "checks_passed": passed}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
