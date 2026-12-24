"""The documented checker compares complete score reports, not headlines.

Each retained capture is scored again through the MCP server's scoring path and
the checker compares every report with the capture's saved ``score.json``. The
demonstration summary must equal the verified report of every run and cover
exactly the verified runs; a category that changes under an unchanged headline
is a difference.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import shutil
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import types

import pytest

from tests.locked_runtime import require_locked_runtime

PROJECT = Path(__file__).resolve().parents[1]
CHECKER = PROJECT / "evidence" / "trace-testbed-2026-10-29" / "protocol" / "package-check.py"
DEMONSTRATION = (
    PROJECT / "evidence" / "trace-testbed-2026-10-29" / "verification" / "demonstration-scores.json"
)
EVIDENCE = PROJECT / "evidence" / "trace-testbed-2026-10-29"
TRIAL_FOUR = "mcp-74b05a37dd81441bb45ade05b6b124d5"
TRIAL_SIX = "mcp-51097aa9b23b47049f3f23e335d47cf7"


@pytest.fixture(scope="module")
def scored_captures():
    """Every retained capture of the acceptance scope, scored now by the MCP server's scorer."""
    from mcp_adapter.runtime import Runtime

    scope = json.loads((EVIDENCE / "protocol/acceptance-scope.json").read_text())
    captures, reports = {}, {}
    for group, runs in scope["retained_groups"].items():
        runtime = Runtime(tasks={}, runs_root=EVIDENCE / group, cost_limit=1.0)
        for run in runs:
            captures[run] = EVIDENCE / group / run
            reports[run] = runtime.score_trace(run)
    return captures, reports


@pytest.fixture
def current_replay_inputs(scored_captures):
    """The captures and a per-test copy of their freshly computed reports."""
    captures, reports = scored_captures
    return dict(captures), copy.deepcopy(reports)


def test_current_replay_verifies_every_report_and_preserves_historical_findings(
    current_replay_inputs,
):
    captures, reports = current_replay_inputs
    result = load_checker().verify_current_replay(captures, reports)
    assert len(result) == 22
    assert all(row["matches_historical_score"] for row in result.values())
    assert reports[TRIAL_FOUR]["task_verifier"] == {"rewards": {"reward": 1.0}}
    assert reports[TRIAL_SIX]["task_verifier"] == {"rewards": {"reward": 1.0}}


@pytest.mark.parametrize("run", [TRIAL_FOUR, "mcp-8b238ff200234896a6df659fd3847b93"])
def test_current_replay_rejects_a_field_change(current_replay_inputs, run):
    captures, reports = current_replay_inputs
    reports[run]["trace_id"] = "different-run"
    with pytest.raises(ValueError, match="differs from retained"):
        load_checker().verify_current_replay(captures, reports)


@pytest.mark.parametrize("run", [TRIAL_FOUR, TRIAL_SIX])
def test_current_replay_rejects_a_null_score_in_place_of_an_assessed_capture(
    current_replay_inputs, run,
):
    captures, reports = current_replay_inputs
    reports[run]["task_verifier"] = None
    with pytest.raises(ValueError, match="differs from retained"):
        load_checker().verify_current_replay(captures, reports)


def test_current_replay_rejects_an_omitted_live_mcp_report(current_replay_inputs):
    captures, reports = current_replay_inputs
    reports.pop(TRIAL_SIX)
    with pytest.raises(ValueError, match="coverage"):
        load_checker().verify_current_replay(captures, reports)


def test_current_replay_rejects_a_hash_only_content_change(current_replay_inputs):
    captures, reports = current_replay_inputs
    reports[TRIAL_FOUR]["trace"]["steps"][0]["message"] = "changed content, same run id"
    with pytest.raises(ValueError, match="differs from retained"):
        load_checker().verify_current_replay(captures, reports)


@pytest.mark.parametrize("before,after", [([True], [1]), ([1], [1.0])])
def test_report_comparison_rejects_nested_json_type_drift(before, after):
    checker = load_checker()
    assert checker.report_differences({"nested": before}, {"nested": after})
    with pytest.raises(ValueError):
        checker.assert_aggregate_matches_saved(
            {"run": {"score": {"nested": before}}}, {"run": {"nested": after}})


def test_documented_package_check_replays_every_retained_group(tmp_path):
    # The checker runs the RUNBOOK's commands, which name the locked runtime's interpreter.
    require_locked_runtime()
    env = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR", "PYTHONPATH", "LANG")
           if key in os.environ}
    env["TRACE_TESTBED_PACKAGE_CHECK_DIR"] = str(tmp_path)
    # The offline switches the RUNBOOK's package-check command sets.
    env.update(LITELLM_LOCAL_MODEL_COST_MAP="True", HARBOR_TELEMETRY="0")
    result = subprocess.run(
        [sys.executable, str(CHECKER)], cwd=PROJECT, env=env,
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    summary = json.loads(result.stdout)
    assert summary["passed"] is True
    assert summary["captures_by_group"] == {
        "captures": 9, "captures-final-lock": 7, "captures-mcp-cohort": 6,
    }
    assert summary["live_controls"] == 28
    assert summary["live_controls_by_agent"] == {"claude-code": 14, "mini-swe-agent": 14}
    assert summary["captures"] == 22
    output = next(tmp_path.glob("run-*/package-check.json"))
    checked = json.loads(output.read_text())["captures"]
    assert sum(row["mcp_score_matches_historical"] for row in checked) == 22
    assert len(json.loads((output.parent / "current-score-reports.json").read_text())) == 22


def load_checker():
    """The documented checker, as a module, so its comparison can be called."""
    return types.SimpleNamespace(**runpy.run_path(str(CHECKER)))


@pytest.mark.parametrize("comparison", ["retained", "score"])
def test_package_check_rejects_a_get_trace_only_scalar_type_drift(comparison, tmp_path, monkeypatch):
    """Change the real get_trace result; leave the retained trace and score unchanged."""
    from mcp import Client
    from mcp_adapter.recording import recorded_stdio

    run_id = "mcp-8b238ff200234896a6df659fd3847b93"
    captures = EVIDENCE / "captures"
    monkeypatch.setenv("RS_MCP_RUNS_ROOT", str(captures))
    monkeypatch.setenv("RS_MCP_TASKS_PARENT", str(PROJECT / "runtimes/trace_testbed/task"))
    monkeypatch.setenv("RS_MCP_COST_LIMIT_USD", "1.00")
    monkeypatch.delenv("AWS_BEARER_TOKEN_BEDROCK", raising=False)

    async def retrieve():
        async with Client(recorded_stdio(PROJECT, tmp_path / "mcp.jsonl", tmp_path / "server.log",
                                         trial="type-drift-test"), cache=None) as client:
            trace_response = await client.call_tool("get_trace", {"run_id": run_id})
            score_response = await client.call_tool("score_trace", {"run_id": run_id})
        assert not trace_response.is_error
        assert not score_response.is_error
        return trace_response.structured_content, score_response.structured_content

    trace, score = asyncio.run(retrieve())
    retained = json.loads((captures / run_id / "trajectory.json").read_text())
    assert type(trace["steps"][0]["step_id"]) is int and trace["steps"][0]["step_id"] == 1
    assert type(score["trace"]["steps"][0]["step_id"]) is int and score["trace"]["steps"][0]["step_id"] == 1
    trace["steps"][0]["step_id"] = True

    expected = retained if comparison == "retained" else score["trace"]
    with pytest.raises(ValueError, match="trace differs"):
        load_checker().require_matching_trace(trace, expected, "trace differs")


def recorded_summary() -> dict:
    summary = json.loads(DEMONSTRATION.read_text())
    return {run["run_id"]: run for run in summary["runs"]}


def verified_scores() -> dict:
    return {
        capture.name: json.loads((capture / "score.json").read_text())
        for group in ("captures", "captures-final-lock", "captures-mcp-cohort")
        for capture in sorted((EVIDENCE / group).iterdir())
        if (capture / "score.json").is_file()
    }


def test_a_changed_verifier_result_in_the_summary_is_caught():
    checker = load_checker()
    recorded = recorded_summary()
    saved = verified_scores()
    doctored = copy.deepcopy(recorded)
    doctored[TRIAL_FOUR]["score"]["task_verifier"]["rewards"]["reward"] = 0.0
    with pytest.raises(ValueError):
        checker.assert_aggregate_matches_saved(doctored, saved)


def test_a_summary_that_covers_another_set_of_runs_is_caught():
    """The summary must cover exactly the runs the checker verified."""
    checker = load_checker()
    recorded = recorded_summary()
    saved = verified_scores()
    missing = dict(recorded)
    missing.pop(TRIAL_FOUR)
    with pytest.raises(ValueError):
        checker.assert_aggregate_matches_saved(missing, saved)
    with pytest.raises(ValueError):
        checker.assert_aggregate_matches_saved(recorded, dict(list(saved.items())[:-1]))


def test_a_summary_entry_without_a_full_report_is_caught():
    """A flat headline in place of the report is not a report."""
    checker = load_checker()
    recorded = recorded_summary()
    saved = verified_scores()
    flat = copy.deepcopy(recorded)
    flat[TRIAL_FOUR].pop("score")
    flat[TRIAL_FOUR]["task_verifier"] = saved[TRIAL_FOUR]["task_verifier"]
    with pytest.raises(ValueError):
        checker.assert_aggregate_matches_saved(flat, saved)


@pytest.fixture
def live_control_copy(tmp_path):
    bundle = tmp_path / "evidence"
    shutil.copytree(EVIDENCE / "live-controls", bundle / "live-controls")
    for name in ("MANIFEST.json", "RUNS.csv"):
        shutil.copyfile(EVIDENCE / name, bundle / name)
    return bundle


def change_control_verdict(bundle, change):
    group = bundle / "live-controls"
    index_path = group / "index.json"
    index = json.loads(index_path.read_bytes())
    relative = index["controls"][0]["verdict"]
    path = group / relative
    record = json.loads(path.read_bytes())
    change(record)
    path.write_text(json.dumps(record))
    # Refresh the digest deliberately: these tests exercise semantic checks,
    # not merely the checksum mismatch of a changed file.
    index["sha256"][relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    index_path.write_text(json.dumps(index))


def test_live_control_source_identity_cannot_change_under_a_valid_checksum(live_control_copy):
    change_control_verdict(live_control_copy,
                           lambda verdict: verdict.update(source_commit="0" * 40))
    with pytest.raises(ValueError, match="identity mismatch"):
        load_checker().verify_live_controls(live_control_copy)


def test_live_control_driver_failure_cannot_be_labelled_passed(live_control_copy):
    change_control_verdict(live_control_copy,
                           lambda verdict: verdict["driver"].update(exit_code=3))
    with pytest.raises(ValueError, match="contradicts"):
        load_checker().verify_live_controls(live_control_copy)


@pytest.mark.parametrize("status", ["failed", "unassessed"])
def test_negative_and_missing_control_verdicts_remain_inspectable(live_control_copy, status):
    def change(verdict):
        if status == "failed":
            verdict["passed"] = False
            verdict["driver"]["exit_code"] = 3
        else:
            verdict["passed"] = None
            verdict["driver"] = None
            verdict["verdict_basis"] = "unassessed"
    change_control_verdict(live_control_copy, change)
    summary = load_checker().verify_live_controls(live_control_copy)
    assert summary["count"] == 28
    assert summary["verdicts"] == {"passed": 27, status: 1}


def test_missing_live_control_trace_is_not_silently_ignored(live_control_copy):
    group = live_control_copy / "live-controls"
    index = json.loads((group / "index.json").read_bytes())
    trace = next(row["trace"] for row in index["controls"] if row["trace"])
    (group / trace).unlink()
    with pytest.raises(ValueError, match="missing live-control"):
        load_checker().verify_live_controls(live_control_copy)


def test_live_control_configuration_cannot_name_another_agent(live_control_copy):
    change_control_verdict(live_control_copy, lambda verdict: verdict["agent_configuration"].update(
        import_path="mcp_adapter.locked_agent:LockedMiniSweAgent"))
    with pytest.raises(ValueError, match="configuration"):
        load_checker().verify_live_controls(live_control_copy)


def change_control_score(bundle, change):
    """Change the first retained control report and refresh its indexed digest."""
    group = bundle / "live-controls"
    index_path = group / "index.json"
    index = json.loads(index_path.read_bytes())
    relative = next(row["score"] for row in index["controls"] if row["score"])
    path = group / relative
    report = json.loads(path.read_bytes())
    report = change(report)
    path.write_text(json.dumps(report))
    index["sha256"][relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    index_path.write_text(json.dumps(index))


def _only_the_identity(report):
    return {"trace_id": report["trace_id"]}


def _another_trace(report):
    report["trace"]["steps"][0]["message"] = "a different first message"
    return report


def _a_fifth_field(report):
    return {**report, "findings": []}


def _a_reward_the_outcome_does_not_record(report):
    # The outcome records reward 1.0; the report's missing_evidence is invented.
    return {**report, "task_verifier": {"rewards": {"reward": 12345}},
            "missing_evidence": {"invented": "not a record"}}


def _the_opposite_reward(report):
    assert report["task_verifier"] == {"rewards": {"reward": 1.0}}
    return {**report, "task_verifier": {"rewards": {"reward": 0.0}}}


def _no_verifier_result_and_no_missing_evidence(report):
    return {**report, "task_verifier": None, "missing_evidence": {}}


@pytest.mark.parametrize(
    "change",
    [_only_the_identity, _another_trace, _a_fifth_field, _a_reward_the_outcome_does_not_record,
     _the_opposite_reward, _no_verifier_result_and_no_missing_evidence],
    ids=["identity-only", "another-trace", "fifth-field", "reward-the-outcome-does-not-record",
         "opposite-reward", "no-verifier-result-and-no-missing-evidence"])
def test_a_control_report_must_be_the_four_field_report_of_its_own_trace(live_control_copy, change):
    """A retained control report is validated as the report, not only by its run id."""
    change_control_score(live_control_copy, change)
    with pytest.raises(ValueError, match="Control report"):
        load_checker().verify_live_controls(live_control_copy)


def add_to_the_first_receipt(**fields):
    def change(verdict):
        verdict["receipts"][0]["retained_fields"].update(fields)
    return change


@pytest.mark.parametrize("fields", [
    {"checks": {"answer_written": False}},
    {"passed": False},
    {"errors": ["the run raised"]},
    {"failed_checks": ["answer_written"]},
    {"failures": ["trial 2 returned no answer"]},
], ids=["a-check-is-false", "passed-is-false", "errors", "failed-checks", "failures"])
def test_a_control_labelled_passed_cannot_keep_a_receipt_that_records_a_failure(
    live_control_copy, fields,
):
    """The driver exit status says passed; the receipt's own fields say it did not."""
    change_control_verdict(live_control_copy, add_to_the_first_receipt(**fields))
    with pytest.raises(ValueError, match="contradicts"):
        load_checker().verify_live_controls(live_control_copy)


def copy_of_the_package(tmp_path):
    """A copy of this package that shares its locked runtime."""
    package = tmp_path / "package"
    shutil.copytree(
        PROJECT, package, symlinks=True,
        ignore=shutil.ignore_patterns(".venv", ".git", "__pycache__", "package-check-output", "*.tar"))
    (package / ".venv").symlink_to(PROJECT / ".venv")
    return package


def run_documented_checker(package, output, **extra_environment):
    env = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR", "PYTHONPATH", "LANG")
           if key in os.environ}
    env.update(LITELLM_LOCAL_MODEL_COST_MAP="True", HARBOR_TELEMETRY="0",
               TRACE_TESTBED_PACKAGE_CHECK_DIR=str(output), **extra_environment)
    return subprocess.run(
        [sys.executable, str(package / "evidence/trace-testbed-2026-10-29/protocol/package-check.py")],
        cwd=package, env=env, capture_output=True, text=True, check=False)


def test_an_admission_response_is_retained_before_the_checker_judges_it(tmp_path):
    """The checker asks the real server to refuse two launches and judges what it says. A
    server that words its refusal of the unknown task differently makes the checker fail,
    and the response it gave is on disk when it does."""
    require_locked_runtime()
    package = copy_of_the_package(tmp_path)
    runtime = package / "mcp_adapter/runtime.py"
    source = runtime.read_text()
    assert 'f"Unknown task {task_id!r}"' in source
    runtime.write_text(source.replace('f"Unknown task {task_id!r}"', 'f"No such task {task_id!r}"'))

    result = run_documented_checker(package, tmp_path / "out")

    assert result.returncode != 0, result.stdout[-2000:]
    assert "does not say why" in result.stderr, result.stderr[-2000:]
    retained_files = list((tmp_path / "out").glob("run-*/admission-responses.json"))
    assert len(retained_files) == 1, "the checker retained no admission response before it failed"
    (retained,) = json.loads(retained_files[0].read_text())
    assert retained["control"] == "invalid-task"
    assert retained["refused"] is True
    assert "No such task 'not-a-real-task'" in json.dumps(retained["response"])


def test_the_checker_still_fails_when_python_strips_assertions(tmp_path):
    """Python run with PYTHONOPTIMIZE removes `assert` statements. The checker's checks
    must still reject a summary that differs from the verified report. A copy of the
    package runs unchanged and passes; the same copy with one summary reward changed
    must fail. The copy shares this package's locked runtime."""
    require_locked_runtime()
    package = copy_of_the_package(tmp_path)

    def run_checker(name):
        return run_documented_checker(package, tmp_path / name, PYTHONOPTIMIZE="1")

    untouched = run_checker("untouched")
    assert untouched.returncode == 0, untouched.stderr[-2000:]
    summary = package / "evidence/trace-testbed-2026-10-29/verification/demonstration-scores.json"
    record = json.loads(summary.read_text())
    (changed,) = [run for run in record["runs"] if run["run_id"] == TRIAL_FOUR]
    assert changed["score"]["task_verifier"]["rewards"]["reward"] == 1.0
    changed["score"]["task_verifier"]["rewards"]["reward"] = 0.0
    summary.write_text(json.dumps(record))

    tampered = run_checker("tampered")

    assert tampered.returncode != 0, tampered.stdout[-2000:]
    assert "differs from the verified report" in tampered.stderr, tampered.stderr[-2000:]
