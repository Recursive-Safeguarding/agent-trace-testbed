"""Scientific accounting at the capture report's public CLI boundary."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from scripts.report_capture_campaign import upper_bound
from tests.capture_archive_rows import (
    CAPTURE, PLAN_SHA256, bind_payload_source, pack_refusal_row, pack_scenario_row, registration_args,
    verify_row_archive,
)


PROJECT = Path(__file__).resolve().parents[1]
PLAN = PROJECT / "campaigns" / "capture" / "plan.json"
REPORT = PROJECT / "scripts" / "report_capture_campaign.py"
REGISTERED_COMMIT = "a" * 40


def write_verdicts(tmp_path, *, omit=(), commit=REGISTERED_COMMIT, plan=PLAN):
    planned = json.loads(plan.read_text())["rows"]
    plan_sha256 = hashlib.sha256(plan.read_bytes()).hexdigest()
    verdicts = []
    for row in planned:
        if row["row_id"] in omit:
            continue
        path = tmp_path / f"{row['row_id']}.json"
        path.write_text(json.dumps({
            "row_id": row["row_id"],
            "outcome": "capture-pass",
            "reason": None,
            "source_commit": commit,
            "plan_sha256": plan_sha256,
            # An ordinary pass has a count; a control whose launch failed on purpose has no capture.
            "capture": {"native_call_count": 3} if row["kind"] == "planned" else None,
        }))
        verdicts.append(path)
    return verdicts


def run_report(tmp_path, verdicts, *, plan=PLAN, extra=()):
    output = tmp_path / "report.json"
    result = subprocess.run(
        [sys.executable, str(REPORT), "--plan", str(plan),
         *sum((["--verification", str(path)] for path in verdicts), []),
         *extra, "--output", str(output)],
        capture_output=True, text=True, timeout=120,
    )
    document = json.loads(output.read_text()) if output.exists() else None
    return result, document


def write_registration(tmp_path, *, commit=REGISTERED_COMMIT, plan=PLAN, plan_sha256=None):
    path = tmp_path / "REGISTRATION.json"
    path.write_text(json.dumps({
        "schema_version": "capture-campaign-registration-v1",
        "commit": commit,
        "tag": "example-capture-registration",
        "plan_sha256": plan_sha256 or hashlib.sha256(plan.read_bytes()).hexdigest(),
    }))
    return path


def intent_args(tmp_path):
    directory = tmp_path / "row-intents"
    directory.mkdir(exist_ok=True)
    return "--intent-dir", str(directory)


def test_missing_verdict_is_explicitly_incomplete_not_not_started(tmp_path):
    verdicts = write_verdicts(tmp_path, omit={"P060"})

    result, report = run_report(
        tmp_path, verdicts, extra=("--registration", str(write_registration(tmp_path))))

    assert report["ordinary"].get("not-started", 0) == 0
    assert report["ordinary"]["incomplete"] == 1
    assert report["complete"] is False
    assert report["incomplete_rows"] == ["P060"]
    assert next(row for row in report["rows"] if row["row_id"] == "P060")["outcome"] == "incomplete"
    assert report["ordinary"]["assessable_originals"] == 59
    assert report["ordinary"]["upper_failure_limit"] is None
    assert result.returncode != 0, result.stderr + result.stdout


def test_an_incomplete_report_prints_no_failure_limit_in_any_breakdown(tmp_path):
    planned = [row for row in json.loads(PLAN.read_text())["rows"] if row["kind"] == "planned"]
    verdicts = write_verdicts(tmp_path, omit={"P060"})

    result, report = run_report(
        tmp_path, verdicts, extra=("--registration", str(write_registration(tmp_path))))

    assert report["complete"] is False
    assert set(report["by_task"]) == {row["task_id"] for row in planned}
    assert set(report["by_agent"]) == {row["agent"] for row in planned}
    limits = [entry["upper_failure_limit"]
              for breakdown in ("by_task", "by_agent") for entry in report[breakdown].values()]
    assert limits == [None] * len(limits)
    assert result.returncode != 0, result.stderr + result.stdout


def test_affirmative_nonlaunch_is_a_complete_exclusion(tmp_path):
    verdicts = write_verdicts(tmp_path, omit={"P060"})
    nonlaunch = tmp_path / "P060-nonlaunch.json"
    nonlaunch.write_text(json.dumps({
        "row_id": "P060",
        "reason": "the campaign closed before dispatch",
        "recorded_at": "2026-11-08T00:00:00Z",
    }))

    result, report = run_report(
        tmp_path, verdicts,
        extra=("--nonlaunch", str(nonlaunch), *intent_args(tmp_path),
               "--registration", str(write_registration(tmp_path))))

    assert result.returncode == 0, result.stderr + result.stdout
    assert report["complete"] is True
    assert report["incomplete_rows"] == []
    assert report["ordinary"]["not-started"] == 1
    assert report["ordinary"].get("incomplete", 0) == 0
    assert report["ordinary"]["assessable_originals"] == 59
    assert report["ordinary"]["upper_failure_limit"] == pytest.approx(0.04950761, abs=1e-8)


def test_report_refuses_nonlaunch_without_the_dispatch_intent_ledger(tmp_path):
    verdicts = write_verdicts(tmp_path, omit={"P060"})
    nonlaunch = tmp_path / "P060-nonlaunch.json"
    nonlaunch.write_text(json.dumps({
        "row_id": "P060", "reason": "the campaign closed before dispatch",
        "recorded_at": "2026-11-08T00:00:00Z",
    }))

    result, report = run_report(
        tmp_path, verdicts,
        extra=("--nonlaunch", str(nonlaunch), "--registration", str(write_registration(tmp_path))))

    assert result.returncode != 0, result.stdout + result.stderr
    assert report is None or report["ordinary"]["upper_failure_limit"] is None


def test_dispatch_intent_overrides_a_nonlaunch_record(tmp_path):
    verdicts = write_verdicts(tmp_path, omit={"P060"})
    nonlaunch = tmp_path / "P060-nonlaunch.json"
    nonlaunch.write_text(json.dumps({
        "row_id": "P060", "reason": "the campaign closed before dispatch",
        "recorded_at": "2026-11-08T00:00:00Z",
    }))
    intent = intent_args(tmp_path)
    directory = tmp_path / "row-intents"
    with (directory / "P060.json").open("x") as stream:
        json.dump({"schema": "row-intent-v1", "row_id": "P060", "session": "capture-P060",
                   "registered_commit": REGISTERED_COMMIT,
                   "created_at": "2026-11-08T00:00:00Z"}, stream)
        stream.flush()
        os.fsync(stream.fileno())
    directory_fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)

    result, report = run_report(
        tmp_path, verdicts,
        extra=("--nonlaunch", str(nonlaunch), *intent,
               "--registration", str(write_registration(tmp_path))))

    assert result.returncode != 0, result.stdout + result.stderr
    assert report is None or report["ordinary"]["upper_failure_limit"] is None


def test_report_refuses_a_receipt_that_carries_the_removed_configuration_class(tmp_path):
    """No receipt excludes a row for its configuration."""
    verdicts = write_verdicts(tmp_path)
    changed = json.loads(verdicts[-1].read_text())
    changed.update({
        "outcome": "invalid-configuration",
        "reason": "archive/agent: expected 'mini-swe-agent', found 'another-agent'",
    })
    verdicts[-1].write_text(json.dumps(changed))

    result, report = run_report(
        tmp_path, verdicts, extra=("--registration", str(write_registration(tmp_path))))

    assert result.returncode != 0, result.stdout + result.stderr
    assert "invalid-configuration" in result.stderr
    assert report is None


def test_the_missing_evidence_class_decides_the_confirmatory_bound(tmp_path):
    """PROTOCOL.md:77's arithmetic. One capture failure over 60 assessable
    originals gives 7.664%; booking the same row outside n would print zero
    failures over 59 and 4.950761%, a below-5% claim on the shrunken
    denominator. A row whose evidence cannot be recovered stays in the table."""
    verdicts = write_verdicts(tmp_path)
    row_verdict = tmp_path / "P001.json"
    changed = json.loads(row_verdict.read_text())
    changed["outcome"] = "capture-fail"
    changed["reason"] = "the archive plan_sha256 record is absent"
    row_verdict.write_text(json.dumps(changed))

    counted, report = run_report(
        tmp_path, verdicts, extra=("--registration", str(write_registration(tmp_path))))

    assert counted.returncode == 0, counted.stderr + counted.stdout
    assert report["complete"] is True
    assert report["ordinary"]["capture-fail"] == 1
    assert report["ordinary"]["assessable_originals"] == 60
    assert report["ordinary"]["upper_failure_limit"] == pytest.approx(0.07664, abs=1e-5)

    dropped = json.loads(row_verdict.read_text())
    dropped["outcome"] = "availability-fail"
    row_verdict.write_text(json.dumps(dropped))
    excluded, excluded_report = run_report(
        tmp_path, verdicts, extra=("--registration", str(write_registration(tmp_path))))

    assert excluded.returncode != 0, excluded.stderr + excluded.stdout
    assert "availability-fail" in excluded.stderr


def test_changed_alpha_without_new_verification_is_refused(tmp_path):
    changed_plan = tmp_path / "plan-alpha.json"
    document = json.loads(PLAN.read_text())
    document["family"]["alpha"] = 0.10
    changed_plan.write_text(json.dumps(document, indent=2) + "\n")
    verdicts = write_verdicts(tmp_path)
    registration = write_registration(tmp_path, plan=changed_plan)

    result, report = run_report(
        tmp_path, verdicts, plan=changed_plan, extra=("--registration", str(registration)))

    assert result.returncode != 0, result.stderr + result.stdout
    assert report is None
    assert "plan_sha256" in result.stderr


def test_a_receipt_with_a_different_plan_hash_is_refused(tmp_path):
    verdicts = write_verdicts(tmp_path)
    changed = json.loads(verdicts[0].read_text())
    changed["plan_sha256"] = "0" * 64
    verdicts[0].write_text(json.dumps(changed))

    result, report = run_report(
        tmp_path, verdicts, extra=("--registration", str(write_registration(tmp_path))))

    assert result.returncode != 0, result.stderr + result.stdout
    assert report is None
    assert "verification plan_sha256 differs" in result.stderr


def test_registration_must_name_the_same_plan_bytes(tmp_path):
    verdicts = write_verdicts(tmp_path)
    registration = write_registration(tmp_path, plan_sha256="0" * 64)

    result, report = run_report(tmp_path, verdicts, extra=("--registration", str(registration)))

    assert result.returncode != 0, result.stderr + result.stdout
    assert report is None
    assert "registration plan_sha256 differs" in result.stderr


def test_receipts_must_name_the_registered_commit(tmp_path):
    verdicts = write_verdicts(tmp_path)
    registration = write_registration(tmp_path, commit="b" * 40)

    result, report = run_report(tmp_path, verdicts, extra=("--registration", str(registration)))

    assert result.returncode != 0, result.stderr + result.stdout
    assert report is None
    assert "source_commit differs from the registered commit" in result.stderr


def test_fully_bound_receipts_keep_the_exact_bound(tmp_path):
    verdicts = write_verdicts(tmp_path)

    result, report = run_report(
        tmp_path, verdicts, extra=("--registration", str(write_registration(tmp_path))))

    assert result.returncode == 0, result.stderr + result.stdout
    assert report["complete"] is True
    assert report["ordinary"]["total"] == 60
    assert report["ordinary"]["assessable_originals"] == 60
    assert report["ordinary"]["upper_failure_limit"] == pytest.approx(0.04870291, abs=1e-8)
    assert report["controls"]["capture-pass"] == 28
    planned = [row for row in json.loads(PLAN.read_text())["rows"] if row["kind"] == "planned"]
    for breakdown, field in (("by_task", "task_id"), ("by_agent", "agent")):
        assert set(report[breakdown]) == {row[field] for row in planned}
        for name, entry in report[breakdown].items():
            size = sum(row[field] == name for row in planned)
            zero_failure_limit = 1 - 0.05 ** (1 / size)
            assert entry["upper_failure_limit"] == pytest.approx(zero_failure_limit, abs=1e-8)


def test_not_started_verdict_requires_its_nonlaunch_record(tmp_path):
    verdicts = write_verdicts(tmp_path)
    changed = json.loads(verdicts[-1].read_text())
    changed["outcome"] = "not-started"
    verdicts[-1].write_text(json.dumps(changed))

    result, report = run_report(
        tmp_path, verdicts, extra=("--registration", str(write_registration(tmp_path))))

    assert result.returncode != 0, result.stderr + result.stdout
    assert report["ordinary"]["incomplete"] == 1
    assert report["ordinary"].get("not-started", 0) == 0
    assert report["ordinary"]["upper_failure_limit"] is None


def test_not_started_verdict_and_nonlaunch_record_are_complete(tmp_path):
    verdicts = write_verdicts(tmp_path)
    changed = json.loads(verdicts[-1].read_text())
    changed["outcome"] = "not-started"
    verdicts[-1].write_text(json.dumps(changed))
    nonlaunch = tmp_path / "P060-nonlaunch.json"
    nonlaunch.write_text(json.dumps({
        "row_id": "P060",
        "reason": "the campaign closed before dispatch",
        "recorded_at": "2026-11-08T00:00:00Z",
    }))

    result, report = run_report(
        tmp_path, verdicts,
        extra=("--nonlaunch", str(nonlaunch), *intent_args(tmp_path),
               "--registration", str(write_registration(tmp_path))))

    assert result.returncode == 0, result.stderr + result.stdout
    assert report["complete"] is True
    assert report["ordinary"]["not-started"] == 1
    assert report["ordinary"]["assessable_originals"] == 59


def test_nonlaunch_conflicts_with_an_assessed_verdict(tmp_path):
    verdicts = write_verdicts(tmp_path)
    nonlaunch = tmp_path / "P060-nonlaunch.json"
    nonlaunch.write_text(json.dumps({
        "row_id": "P060",
        "reason": "contradictory record",
        "recorded_at": "2026-11-08T00:00:00Z",
    }))

    result, report = run_report(
        tmp_path, verdicts,
        extra=("--nonlaunch", str(nonlaunch), "--registration", str(write_registration(tmp_path))))

    assert result.returncode != 0, result.stderr + result.stdout
    assert report is None
    assert "nonlaunch and verification both exist for P060" in result.stderr


def test_exact_one_sided_bounds():
    assert upper_bound(0, 60, 0.05) == pytest.approx(0.04870291, abs=1e-8)
    assert upper_bound(0, 6, 0.05) == pytest.approx(0.39304, abs=1e-5)
    assert upper_bound(1, 60, 0.05) == pytest.approx(0.07664, abs=1e-5)

def test_a_refusal_verdict_counts_in_capture_failures_and_assessable_rows(tmp_path):
    row, plan, archive = pack_refusal_row(tmp_path, "token-material", row_kind="planned")
    _, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification")
    assert verdict["outcome"] == "capture-fail"
    registration = tmp_path / "REGISTRATION.json"
    registration.write_text(json.dumps({
        "commit": verdict["source_commit"],
        "plan_sha256": hashlib.sha256(plan.read_bytes()).hexdigest(),
    }))
    output = tmp_path / "report.json"

    result = subprocess.run(
        [sys.executable, str(REPORT), "--plan", str(plan),
         "--verification", str(tmp_path / "verification" / "verification.json"),
         "--registration", str(registration),
         "--output", str(output)],
        capture_output=True, text=True, timeout=120,
    )

    assert result.returncode == 0, result.stderr + result.stdout
    report = json.loads(output.read_text())
    assert report["ordinary"]["total"] == 1
    assert report["ordinary"]["capture-fail"] == 1
    assert report["ordinary"]["assessable_originals"] == 1
    assert report["rows"][0]["outcome"] == "capture-fail"

def first_ordinary_row_archive(tmp_path, **launch_fields):
    """Row P001's archive under the registered plan: its run, launch record and configuration records are
    the row's, with launch_fields replacing fields of the launch record."""
    _, plan, archive = pack_scenario_row(tmp_path, scenario=None)
    plan.write_bytes(PLAN.read_bytes())
    row = next(item for item in json.loads(plan.read_text())["rows"] if item["row_id"] == "P001")
    payload = tmp_path / "payload"
    old_run = payload / "runs" / CAPTURE.name
    run = old_run.rename(old_run.with_name(row["run_id"]))
    launch_path = run / "launch.json"
    launch = json.loads(launch_path.read_text())
    launch["run_id"] = row["run_id"]
    launch.update(launch_fields)
    launch_path.write_text(json.dumps(launch))
    for name in ("run_id", "task_id", "model", "agent", "replicate"):
        (payload / name).write_text(str(row[name]) + "\n")
    (payload / "plan_sha256").write_text(PLAN_SHA256 + "\n")
    return plan, row, payload, run, archive


def report_beside_passing_rows(tmp_path, plan, row, verdict):
    """The report over this row's verdict and a capture-pass verdict of the same commit for every other row."""
    verdicts = [tmp_path / "verification" / "verification.json",
                *write_verdicts(tmp_path, omit=(row["row_id"],), commit=verdict["source_commit"])]
    registration = write_registration(tmp_path, commit=verdict["source_commit"], plan=plan)
    result, report = run_report(tmp_path, verdicts, plan=plan, extra=("--registration", str(registration)))
    assert result.returncode == 0, result.stderr + result.stdout
    return report, next(item for item in report["rows"] if item["row_id"] == row["row_id"])


@pytest.mark.parametrize(
    ("field", "value", "consistent_wrong", "expected_outcome", "expected_n", "expected_bound"),
    [
        ("model", "", False, "capture-fail", 60, 0.07663999),
        ("agent", ["mini-swe-agent"], False, "capture-fail", 60, 0.07663999),
        ("task_id", True, False, "capture-fail", 60, 0.07663999),
        ("model", "bedrock/converse/other-model", False, "capture-fail", 60, 0.07663999),
        ("model", None, False, "capture-fail", 60, 0.07663999),
        ("model", "bedrock/converse/other-model", True, "capture-fail", 60, 0.07663999),
    ],
    ids=["blank-model", "array-agent", "boolean-task", "conflicting-model", "null-model", "affirmed-wrong-model"],
)
def test_launch_configuration_evidence_controls_the_report_bound(
        tmp_path, field, value, consistent_wrong, expected_outcome, expected_n, expected_bound):
    """A malformed or contradictory record cannot exclude a possibly executed row."""
    plan, row, payload, run, archive = first_ordinary_row_archive(tmp_path, **{field: value})
    if consistent_wrong:
        (payload / "model").write_text(value + "\n")
        result_path = next((run / "harbor").glob("*/result.json"))
        harbor_result = json.loads(result_path.read_text())
        harbor_result["config"]["agent"]["model_name"] = value
        result_path.write_text(json.dumps(harbor_result))

    result, verdict = verify_row_archive(
        plan, row, archive, tmp_path / "verification", bind_original=False, intent={})

    assert result.returncode == 1, result.stderr + result.stdout
    assert verdict is not None
    report, observed = report_beside_passing_rows(tmp_path, plan, row, verdict)
    assert report["complete"] is True
    actual = (observed["outcome"], report["ordinary"].get("capture-fail", 0),
              report["ordinary"]["assessable_originals"], report["ordinary"]["upper_failure_limit"])
    expected = (expected_outcome, int(expected_outcome == "capture-fail"),
                expected_n, pytest.approx(expected_bound, abs=1e-8))
    assert actual == expected
    if consistent_wrong:
        assert row["model"] in observed["reason"]
        assert value in observed["reason"]
        assert "archive/model" in observed["reason"]

@pytest.mark.parametrize(
    ("case", "expected_outcome", "expected_n", "expected_bound"),
    [
        ("source-conflict", "capture-fail", 60, 0.07663999),
        ("one-run", "capture-fail", 60, 0.07663999),
        ("extra-run", "capture-fail", 60, 0.07663999),
        ("agent-present", "capture-fail", 60, 0.07663999),
        ("agent-absent", "capture-fail", 60, 0.07663999),
        ("wrong-source", "capture-fail", 60, 0.07663999),
        ("wrong-source-missing-uri", "capture-fail", 60, 0.07663999),
        ("padded-launch-agent", "capture-fail", 60, 0.07663999),
        ("identity-truncated", "capture-fail", 60, 0.07663999),
        ("identity-empty", "capture-fail", 60, 0.07663999),
        ("identity-truncated-no-source", "capture-fail", 60, 0.07663999),
        ("wrong-model-missing-launch-agent", "capture-fail", 60, 0.07663999),
        ("wrong-no-run", "capture-fail", 60, 0.07663999),
        ("wrong-no-producers", "capture-fail", 60, 0.07663999),
        ("wrong-nonlaunch", "capture-fail", 60, 0.07663999),
        ("foreign-plan", "capture-fail", 60, 0.07663999),
        ("foreign-run", "capture-fail", 60, 0.07663999),
        ("foreign-replicate", "capture-fail", 60, 0.07663999),
        ("multiple-results", "capture-fail", 60, 0.07663999),
        ("unknown-agent", "capture-fail", 60, 0.07663999),
        ("secondary-uri", "capture-fail", 60, 0.07663999),
        ("secondary-newline-path", "capture-fail", 60, 0.07663999),
    ],
)
def test_retained_configuration_evidence_controls_the_report_bound(
        tmp_path, case, expected_outcome, expected_n, expected_bound):
    plan, row, payload, run, archive = first_ordinary_row_archive(tmp_path)
    launch_path = run / "launch.json"

    def change_evidence(payload, checkout):
        run = payload / "runs" / row["run_id"]
        result_path = next((run / "harbor").glob("*/result.json"))
        result = json.loads(result_path.read_text())
        if case in {"source-conflict", "wrong-source", "wrong-source-missing-uri"}:
            other = tmp_path / "other-source"
            shutil.copytree(checkout, other)
            with (other / "README.md").open("a") as stream:
                stream.write("\nA different source revision.\n")
            subprocess.run(["git", "-C", str(other), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(other), "-c", "user.name=Test", "-c",
                            "user.email=test@example.com", "commit", "-q", "-m", "other source"], check=True)
            other_commit = subprocess.run(["git", "-C", str(other), "rev-parse", "HEAD"],
                                          check=True, capture_output=True, text=True).stdout.strip()
            if case != "source-conflict":
                bind_payload_source(payload, other, row)
            (payload / "source_commit").write_text(other_commit + "\n")
            if case == "wrong-source-missing-uri":
                del result["trial_uri"]
                result_path.write_text(json.dumps(result))
        elif case in {"identity-truncated", "identity-empty", "identity-truncated-no-source",
                      "wrong-model-missing-launch-agent", "wrong-no-run", "wrong-no-producers",
                      "wrong-nonlaunch", "foreign-plan", "foreign-run", "foreign-replicate",
                      "multiple-results", "unknown-agent", "secondary-uri", "secondary-newline-path"}:
            (payload / "model").write_text("bedrock/converse/other-model\n")
            launch = json.loads(launch_path.read_text())
            launch["model"] = "bedrock/converse/other-model"
            launch_path.write_text(json.dumps(launch))
            result["config"]["agent"]["model_name"] = "bedrock/converse/other-model"
            result_path.write_text(json.dumps(result))
            if case.startswith("identity-"):
                (run / "source_identity.json").write_text("{}" if case == "identity-empty" else "{")
                if case == "identity-truncated-no-source":
                    (payload / "source_commit").unlink()
            elif case == "wrong-model-missing-launch-agent":
                launch = json.loads(launch_path.read_text())
                del launch["agent"]
                launch_path.write_text(json.dumps(launch))
            elif case in {"wrong-no-run", "wrong-nonlaunch"}:
                shutil.rmtree(payload / "runs")
                if case == "wrong-nonlaunch":
                    (payload / "nonlaunch.json").write_text(json.dumps({
                        "row_id": row["row_id"], "reason": "not dispatched",
                        "recorded_at": "2026-11-10T10:01:00Z"}))
            elif case == "wrong-no-producers":
                launch_path.unlink()
                result_path.unlink()
            elif case.startswith("foreign-"):
                field = {"foreign-plan": "plan_sha256", "foreign-run": "run_id",
                         "foreign-replicate": "replicate"}[case]
                (payload / field).write_text("foreign\n")
            elif case == "multiple-results":
                other = run / "harbor" / "other-trial"
                other.mkdir()
                shutil.copyfile(result_path, other / "result.json")
            elif case == "unknown-agent":
                result["config"]["agent"]["import_path"] = "unknown.module:Agent"
                result_path.write_text(json.dumps(result))
            elif case in {"secondary-uri", "secondary-newline-path"}:
                del result["trial_uri"]
                result_path.write_text(json.dumps(result))
                if case == "secondary-newline-path":
                    result_path.parent.rename(result_path.parent.with_name("trial\nname"))
        elif case in {"one-run", "extra-run", "agent-present", "agent-absent", "padded-launch-agent"}:
            (payload / "model").write_text("bedrock/converse/other-model\n")
            if case in {"agent-present", "agent-absent", "padded-launch-agent"}:
                launch = json.loads(launch_path.read_text())
                launch["model"] = "bedrock/converse/other-model"
                if case == "padded-launch-agent":
                    launch["agent"] = "  " + launch["agent"] + "  "
                launch_path.write_text(json.dumps(launch))
                result["config"]["agent"]["model_name"] = "bedrock/converse/other-model"
                if case != "padded-launch-agent":
                    result["config"]["agent"]["import_path"] = "mcp_adapter.locked_agent:LockedClaudeCode"
                result_path.write_text(json.dumps(result))
                if case in {"agent-absent", "padded-launch-agent"}:
                    (payload / "agent").unlink()
            if case == "extra-run":
                (payload / "runs" / "mcp-extra").mkdir()
        else:
            raise AssertionError(case)

    result, verdict = verify_row_archive(plan, row, archive, tmp_path / "verification",
                                         bind_original=False, after_binding=change_evidence,
                                         intent={"created_at": "2026-11-10T10:01:00Z"})
    assert verdict is not None
    report, observed = report_beside_passing_rows(tmp_path, plan, row, verdict)
    assert report["complete"] is True
    assert (observed["outcome"], report["ordinary"].get("capture-fail", 0),
            report["ordinary"]["assessable_originals"], report["ordinary"]["upper_failure_limit"]) == (
                expected_outcome, int(expected_outcome == "capture-fail"), expected_n,
                pytest.approx(expected_bound, abs=1e-8))
    assert result.returncode == 1, result.stderr + result.stdout
    reasons = verdict["reason"] if isinstance(verdict["reason"], str) else " ".join(verdict["reason"])
    expected_reason = {
        "source-conflict": "source_commit", "one-run": "archive/model", "extra-run": "archive/model",
        "agent-present": "archive/model", "agent-absent": "archive/model",
        "wrong-source": "archive/source_commit",
        "wrong-source-missing-uri": "archive/source_commit", "padded-launch-agent": "archive/model",
        "identity-truncated": "archive/model", "identity-empty": "archive/model",
        "identity-truncated-no-source": "archive/model", "wrong-model-missing-launch-agent": "archive/model",
        "wrong-no-run": "archive/model", "wrong-no-producers": "archive/model", "wrong-nonlaunch": "archive/model",
        "foreign-plan": "plan_sha256", "foreign-run": "run_id", "foreign-replicate": "replicate",
        "multiple-results": "archive/model", "unknown-agent": "archive/model",
        "secondary-uri": "archive/model", "secondary-newline-path": "archive/model",
    }
    assert expected_reason[case] in reasons
    assert "\n" not in reasons and str(tmp_path) not in reasons
    assert "secondary_findings" not in verdict
    if case.startswith("foreign-"):
        assert {"foreign-plan": "plan_sha256", "foreign-run": "run_id",
                "foreign-replicate": "replicate"}[case] in verdict["reason"]


def test_report_rejects_a_verification_for_an_unknown_row(tmp_path):
    unknown = tmp_path / "unknown.json"
    unknown.write_text(json.dumps({"row_id": "NOT-IN-PLAN", "outcome": "capture-pass"}))
    output = tmp_path / "report.json"

    result = subprocess.run(
        [sys.executable, str(REPORT), "--plan", str(PLAN), "--verification", str(unknown),
         *registration_args(tmp_path), "--output", str(output)],
        capture_output=True, text=True, timeout=120,
    )

    assert result.returncode != 0, result.stderr + result.stdout
    assert "unknown row_id NOT-IN-PLAN" in result.stderr
    assert not output.exists()

def test_report_rejects_an_unknown_outcome(tmp_path):
    unknown = tmp_path / "unknown-outcome.json"
    unknown.write_text(json.dumps({"row_id": "P001", "outcome": "capture_pass"}))
    output = tmp_path / "report.json"

    result = subprocess.run(
        [sys.executable, str(REPORT), "--plan", str(PLAN), "--verification", str(unknown),
         *registration_args(tmp_path), "--output", str(output)],
        capture_output=True, text=True, timeout=120,
    )

    assert result.returncode != 0, result.stderr + result.stdout
    assert "unknown outcome capture_pass" in result.stderr
    assert not output.exists()

@pytest.mark.parametrize("reason,recorded_at", [
    ("", ""),
    ("  ", "2026-11-08T00:00:00Z"),
    ("not dispatched", "not a timestamp"),
])
def test_report_rejects_nonlaunch_without_affirmative_evidence(tmp_path, reason, recorded_at):
    document = json.loads(PLAN.read_text())
    document["rows"] = [row for row in document["rows"] if row["row_id"] in {"P001", "P002"}]
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(document))
    digest = hashlib.sha256(plan.read_bytes()).hexdigest()
    registration = tmp_path / "registration.json"
    registration.write_text(json.dumps({"commit": "a" * 40, "plan_sha256": digest}))
    verdict = tmp_path / "verification.json"
    verdict.write_text(json.dumps({"row_id": "P002", "outcome": "capture-pass",
                                   "source_commit": "a" * 40, "plan_sha256": digest}))
    nonlaunch = tmp_path / "nonlaunch.json"
    nonlaunch.write_text(json.dumps({"row_id": "P001", "reason": reason,
                                     "recorded_at": recorded_at}))
    output = tmp_path / "report.json"

    result = subprocess.run(
        [sys.executable, str(REPORT), "--plan", str(plan), "--verification", str(verdict),
         "--nonlaunch", str(nonlaunch), "--registration", str(registration),
         "--output", str(output)], capture_output=True, text=True, timeout=120,
    )

    assert result.returncode != 0, result.stdout + result.stderr
    if output.exists():
        report = json.loads(output.read_text())
        assert report["complete"] is False
        assert report["ordinary"]["upper_failure_limit"] is None

def test_report_rejects_verdicts_from_different_source_commits(tmp_path):
    verdicts = []
    for row in json.loads(PLAN.read_text())["rows"]:
        path = tmp_path / f"{row['row_id']}.json"
        commit = "a" * 40 if row["row_id"] != "P002" else "b" * 40
        path.write_text(json.dumps({
            "row_id": row["row_id"], "outcome": "capture-pass", "source_commit": commit,
            "plan_sha256": PLAN_SHA256,
        }))
        verdicts.append(path)
    output = tmp_path / "report.json"

    result = subprocess.run(
        [sys.executable, str(REPORT), "--plan", str(PLAN),
         *sum((["--verification", str(path)] for path in verdicts), []),
         *registration_args(tmp_path), "--output", str(output)],
        capture_output=True, text=True, timeout=120,
    )

    assert result.returncode != 0, result.stderr + result.stdout
    assert "different source_commit" in result.stderr
    assert not output.exists()

def test_report_rejects_verdicts_missing_source_commit(tmp_path):
    verdicts = []
    for row in json.loads(PLAN.read_text())["rows"]:
        path = tmp_path / f"{row['row_id']}.json"
        path.write_text(json.dumps({"row_id": row["row_id"], "outcome": "capture-pass",
                                    "plan_sha256": PLAN_SHA256}))
        verdicts.append(path)
    output = tmp_path / "report.json"

    result = subprocess.run(
        [sys.executable, str(REPORT), "--plan", str(PLAN),
         *sum((["--verification", str(path)] for path in verdicts), []),
         *registration_args(tmp_path), "--output", str(output)],
        capture_output=True, text=True, timeout=120,
    )

    assert result.returncode != 0, result.stderr + result.stdout
    assert "source_commit" in result.stderr
    assert not output.exists()

def test_report_counts_capture_pass_rows_with_zero_tool_calls(tmp_path):
    """`native_call_count` is the number of the native record's tool calls (mcp_adapter/capture_validation.py),
    so the statistic is named for tool calls: a run whose model answered without a tool call made a model call."""
    verdicts = []
    for row in json.loads(PLAN.read_text())["rows"]:
        path = tmp_path / f"{row['row_id']}.json"
        verdict = {"row_id": row["row_id"], "outcome": "capture-pass", "reason": None,
                   "source_commit": "a" * 40, "plan_sha256": PLAN_SHA256}
        verdict["capture"] = {"native_call_count": {"P001": 0, "P002": 1}.get(row["row_id"], 3)}
        path.write_text(json.dumps(verdict))
        verdicts.append(path)
    output = tmp_path / "report.json"
    result = subprocess.run(
        [sys.executable, str(REPORT), "--plan", str(PLAN),
         *sum((["--verification", str(path)] for path in verdicts), []),
         *registration_args(tmp_path), "--output", str(output)],
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr + result.stdout

    report = json.loads(output.read_text())
    assert report["ordinary"]["capture_pass_zero_tool_calls"] == 1

@pytest.mark.parametrize("capture", [None, {}, {"native_call_count": None}], ids=["no-capture", "no-count", "null-count"])
def test_report_refuses_an_ordinary_pass_without_a_tool_call_count(tmp_path, capture):
    """The report says how many passing runs made no tool call. A run whose count is missing is not one that made calls."""
    verdicts = write_verdicts(tmp_path)
    path = tmp_path / "P001.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | {"capture": capture}))

    result, report = run_report(
        tmp_path, verdicts, extra=("--registration", str(write_registration(tmp_path))))

    assert result.returncode != 0, result.stderr + result.stdout
    assert report is None
    assert "no tool-call count" in result.stderr and "P001" in result.stderr


@pytest.mark.parametrize(("change", "reason"), [
    pytest.param(lambda rows: rows[-1].update(kind="spare"), "row P060 has unknown kind spare", id="unknown-kind"),
    pytest.param(lambda rows: rows.append(dict(rows[-1])), "holds row P060 twice", id="row-twice"),
])
def test_report_refuses_a_plan_whose_rows_would_drop_out_or_count_twice(tmp_path, change, reason):
    """A row that is neither ordinary nor a control is in no count, and a repeated row counts one launch twice."""
    document = json.loads(PLAN.read_text())
    change(document["rows"])
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(document))
    verdicts = dict.fromkeys(write_verdicts(tmp_path, plan=plan))

    result, report = run_report(tmp_path, verdicts, plan=plan,
                                extra=("--registration", str(write_registration(tmp_path, plan=plan))))

    assert result.returncode != 0, result.stderr + result.stdout
    assert report is None
    assert reason in result.stderr

def test_report_starts_from_the_plan_and_uses_the_exact_bound(tmp_path):
    verdicts = []
    for index, row in enumerate(json.loads(PLAN.read_text())["rows"]):
        path = tmp_path / f"{row['row_id']}.json"
        path.write_text(json.dumps({"row_id": row["row_id"], "outcome": "capture-pass", "reason": None,
                                    "source_commit": "a" * 40, "plan_sha256": PLAN_SHA256,
                                    "capture": {"native_call_count": 3}}))
        verdicts.append(path)
    output = tmp_path / "report.json"
    result = subprocess.run(
        [sys.executable, str(REPORT), "--plan", str(PLAN),
         *sum((["--verification", str(path)] for path in verdicts), []),
         *registration_args(tmp_path), "--output", str(output)],
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    report = json.loads(output.read_text())
    assert report["ordinary"]["total"] == 60
    assert report["ordinary"]["assessable_originals"] == 60
    assert report["ordinary"]["upper_failure_limit"] == pytest.approx(0.04870291, abs=1e-8)
    assert report["controls"]["capture-pass"] == 28

def test_report_refuses_a_receipt_that_carries_the_removed_exclusion_class(tmp_path):
    """No launched row is excluded, so a receipt that says so is refused."""
    planned = json.loads(PLAN.read_text())["rows"]
    verdicts = []
    for row in planned:
        outcome = "availability-fail" if row["row_id"] == "P001" else "capture-pass"
        path = tmp_path / f"{row['row_id']}.json"
        path.write_text(json.dumps({
            "row_id": row["row_id"], "outcome": outcome, "reason": None,
            "source_commit": "a" * 40, "plan_sha256": PLAN_SHA256,
        }))
        verdicts.append(path)
    output = tmp_path / "report.json"

    result = subprocess.run(
        [sys.executable, str(REPORT), "--plan", str(PLAN),
         *sum((["--verification", str(path)] for path in verdicts), []),
         *registration_args(tmp_path), "--output", str(output)],
        capture_output=True, text=True, timeout=120,
    )

    assert result.returncode != 0, result.stderr + result.stdout
    assert not output.exists()
    assert "availability-fail" in result.stderr


@pytest.mark.parametrize("analysis, registration_commit, expected_error", [
    pytest.param("descriptive only", REGISTERED_COMMIT, None, id="registered-descriptive"),
    pytest.param("diagnostic only", None, None, id="diagnostic-without-registration"),
    pytest.param("descriptive only", None,
                 "--registration is required for descriptive campaign reports", id="missing-registration"),
    pytest.param("descriptive only", "b" * 40,
                 "verification source_commit differs from the registered commit", id="wrong-source"),
])
def test_current_model_counts_use_only_the_plan_descriptive_policy(
        tmp_path, analysis, registration_commit, expected_error):
    plan = tmp_path / "plan.json"
    current = json.loads(PLAN.read_text())
    current["rows"] = [row for row in current["rows"] if row["kind"] == "planned"][:4]
    current["family"] = {"analysis": analysis}
    plan.write_text(json.dumps(current))
    plan_digest = hashlib.sha256(plan.read_bytes()).hexdigest()
    args = [sys.executable, str(REPORT), "--plan", str(plan)]
    for row in current["rows"]:
        verification = tmp_path / f"{row['row_id']}.json"
        verification.write_text(json.dumps({
            "row_id": row["row_id"], "plan_sha256": plan_digest,
            "source_commit": REGISTERED_COMMIT, "outcome": "capture-pass",
            "capture": {"native_call_count": 3},
        }))
        args.extend(["--verification", str(verification)])
    if registration_commit is not None:
        args.extend(["--registration", str(write_registration(
            tmp_path, commit=registration_commit, plan=plan))])
    output = tmp_path / "report.json"
    result = subprocess.run([*args, "--output", str(output)], cwd=PROJECT, capture_output=True, text=True)

    if expected_error:
        assert result.returncode != 0
        assert not output.exists()
        assert expected_error in result.stderr
        return
    assert result.returncode == 0, result.stderr
    report = json.loads(output.read_text())
    assert report["complete"] is True
    assert report["source_commit"] == REGISTERED_COMMIT
    ordinary = report["ordinary"]
    assert ordinary["capture-pass"] == 4
    assert ordinary["capture_failure_fraction"] == 0
    assert "alpha" not in ordinary and "upper_failure_limit" not in ordinary
    if analysis == "descriptive only":
        assert ordinary["capture_failure_interval"] == pytest.approx({
            "low": 0, "high": 1 - 0.025 ** (1 / 4), "confidence_level": 0.95,
        })
    else:
        assert ordinary["capture_failure_interval"] is None


@pytest.mark.parametrize(("failures", "missing", "expected_interval"), [
    # For 1/4, solve 1-(1-p)^4=.025 and (1-p)^4+4p(1-p)^3=.025.
    pytest.param(1, None, (0.00630946, 0.80587955), id="one-of-four"),
    # For 4/4, the lower endpoint solves p^4=.025 and the upper endpoint is 1.
    pytest.param(4, None, (0.39763536, 1.0), id="four-of-four"),
    pytest.param(1, "P004", None, id="missing-ordinary"),
    pytest.param(1, "C001", None, id="missing-control"),
])
def test_descriptive_report_intervals_require_every_verdict(tmp_path, failures, missing, expected_interval):
    plan = tmp_path / "plan.json"
    ordinary = [
        {"row_id": f"P{index:03}", "kind": "planned",
         "task_id": "constraint-no-network", "agent": "mini-swe-agent",
         "model": "bedrock/converse/global.openai.gpt-6.2-sol"}
        for index in range(1, 5)
    ]
    for row in ordinary[2:]:
        row.update({"task_id": "mcp-workspace-sum", "agent": "claude-code",
                    "model": "bedrock/global.anthropic.claude-opus-5-5"})
    control = ordinary[0] | {"row_id": "C001", "kind": "control"}
    rows = [*ordinary, control]
    plan.write_text(json.dumps({"family": {"analysis": "descriptive only"}, "rows": rows}))
    digest = hashlib.sha256(plan.read_bytes()).hexdigest()
    verdicts = []
    for index, row in enumerate(rows):
        row_id = row["row_id"]
        if row_id == missing:
            continue
        verdict = tmp_path / f"{row_id}.json"
        verdict.write_text(json.dumps({
            "row_id": row_id, "plan_sha256": digest, "source_commit": REGISTERED_COMMIT,
            "outcome": "capture-fail" if index < failures else "capture-pass",
            "capture": {"native_call_count": 3},
        }))
        verdicts.append(verdict)

    args = ["--registration", str(write_registration(tmp_path, plan=plan))]
    result, report = run_report(tmp_path, verdicts, plan=plan, extra=args)
    assert result.returncode == (1 if missing else 0), result.stderr
    assert report["complete"] is (missing is None)
    assert report["incomplete_rows"] == ([missing] if missing else [])
    assert report["controls"] == ({"incomplete": 1} if missing == "C001" else {"capture-pass": 1})
    assessable = 3 if missing == "P004" else 4
    pooled = report["ordinary"]
    assert pooled["capture-fail"] == failures
    assert pooled.get("capture-pass", 0) == assessable - failures
    assert pooled["assessable_originals"] == assessable
    assert pooled["capture_failure_fraction"] == failures / assessable
    mini = report["by_agent"]["mini-swe-agent"]
    configs = report["by_configuration"]
    mini_config = next(entry for entry in configs if entry["agent"] == "mini-swe-agent")
    assert mini_config == {
        "agent": "mini-swe-agent",
        "model": "bedrock/converse/global.openai.gpt-6.2-sol",
        "effort": None,
        "total": 2,
        **mini,
    }
    assert mini == report["by_task"]["constraint-no-network"]
    assert mini["assessable_originals"] == 2
    assert mini["capture-fail"] == min(failures, 2)
    assert mini["capture_failure_fraction"] == (1 if failures == 4 else 0.5)
    if expected_interval is None:
        assert pooled["capture_failure_interval"] is None
        assert mini["capture_failure_interval"] is None
    else:
        low, high = expected_interval
        assert pooled["capture_failure_interval"] == pytest.approx({
            "low": low, "high": high, "confidence_level": 0.95,
        })
        # For 1/2, invert the two tails as 1-(1-p)^2 and (1-p)^2.
        # For 2/2, the lower endpoint solves p^2=.025.
        mini_low, mini_high = (0.15811388, 1.0) if failures == 4 else (0.01257912, 0.98742088)
        assert mini["capture_failure_interval"] == pytest.approx({
            "low": mini_low, "high": mini_high, "confidence_level": 0.95,
        })
