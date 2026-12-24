"""The capture-row shell recipe fails setup before it packs evidence."""

from __future__ import annotations

import hashlib
import json
import subprocess

import pytest

from tests.capture_row_fixture import (
    archive_member,
    assert_publication_layout,
    build_capture_fixture,
    run_capture,
)


def recipe_project(tmp_path, *, uv_status=0, pytest_status=0):
    fixture = build_capture_fixture(
        tmp_path,
        child_behavior="environment",
        git_strategy="constant",
        uv_status=uv_status,
        pytest_status=pytest_status,
    )
    return fixture.project, fixture.plan, fixture.log, fixture.env


def run_recipe(pkg, plan, env):
    from tests.capture_row_fixture import CaptureFixture

    fixture = CaptureFixture(pkg, plan, pkg.parent / "calls.log", env, pkg.parent / "output", "TEST")
    result = run_capture(fixture)
    return result, fixture.output


def test_a_failed_uv_sync_packs_no_archive(tmp_path):
    pkg, plan, _, env = recipe_project(tmp_path, uv_status=17)
    result, output = run_recipe(pkg, plan, env)
    assert result.returncode != 0, result.stdout + result.stderr
    assert not (output / "row.tar.gz").exists()


def test_a_missing_bedrock_token_packs_no_archive(tmp_path):
    pkg, plan, _, env = recipe_project(tmp_path)
    del env["AWS_BEARER_TOKEN_BEDROCK"]
    result, output = run_recipe(pkg, plan, env)
    assert result.returncode != 0, result.stdout + result.stderr
    assert not (output / "row.tar.gz").exists()


def test_a_missing_plan_value_packs_no_archive(tmp_path):
    pkg, plan, _, env = recipe_project(tmp_path)
    document = json.loads(plan.read_text())
    del document["rows"][0]["model"]
    plan.write_text(json.dumps(document))
    result, output = run_recipe(pkg, plan, env)
    assert result.returncode != 0, result.stdout + result.stderr
    assert not (output / "row.tar.gz").exists()


def test_an_existing_environment_is_still_synced_from_the_lock(tmp_path):
    pkg, plan, log, env = recipe_project(tmp_path)
    result, _ = run_recipe(pkg, plan, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "uv sync --locked --extra mcp --extra dev --python 3.12" in log.read_text()


def test_the_row_plan_supplies_both_guards_and_the_live_deadline(tmp_path):
    pkg, plan, log, env = recipe_project(tmp_path)
    result, _ = run_recipe(pkg, plan, env)
    assert result.returncode == 0, result.stdout + result.stderr
    calls = log.read_text()
    assert "timeout --kill-after=4s 17s" in calls
    assert "pytest TRACE_TESTBED_LIVE_TIMEOUT_SECONDS=23" in calls


def test_the_plan_supplies_cost_and_region(tmp_path):
    pkg, plan, log, env = recipe_project(tmp_path)
    result, output = run_recipe(pkg, plan, env)
    assert result.returncode == 0, result.stdout + result.stderr
    calls = log.read_text()
    assert "RS_MCP_COST_LIMIT_USD=3.5" in calls
    assert "AWS_REGION=eu-west-2" in calls
    assert "AWS_DEFAULT_REGION=eu-west-2" in calls
    assert archive_member(output, "cost_limit_usd").strip() == b"3.5"
    assert archive_member(output, "region").strip() == b"eu-west-2"


@pytest.mark.parametrize(("registered", "ambient", "deliberate", "expected"), [
    (None, "1", None, None),
    (7, "1", None, "7"),
    (None, None, "9", "9"),
    (7, None, "9", "9"),
], ids=["null-clears-ambient", "registered-wins", "control-null", "control-registered"])
def test_step_limit_comes_from_the_plan_before_a_control_override(
    tmp_path, registered, ambient, deliberate, expected,
):
    pkg, plan, log, env = recipe_project(tmp_path)
    document = json.loads(plan.read_text())
    document["settings"]["step_limit"] = registered
    if deliberate is not None:
        document["rows"][0]["driver"]["env"]["RS_MCP_STEP_LIMIT"] = deliberate
    plan.write_text(json.dumps(document))
    if ambient is None:
        env.pop("RS_MCP_STEP_LIMIT", None)
    else:
        env["RS_MCP_STEP_LIMIT"] = ambient

    result, _ = run_recipe(pkg, plan, env)

    assert result.returncode == 0, result.stdout + result.stderr
    record = next(json.loads(line.removeprefix("environment "))
                  for line in log.read_text().splitlines() if line.startswith("environment "))
    assert record["RS_MCP_STEP_LIMIT"] == expected


def test_a_failed_live_test_still_produces_an_evidence_archive(tmp_path):
    pkg, plan, _, env = recipe_project(tmp_path, pytest_status=1)
    result, output = run_recipe(pkg, plan, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert_publication_layout(output)
    assert archive_member(output, "pytest.exit").strip() == b"1"


def test_an_empty_driver_environment_does_not_stop_setup(tmp_path):
    pkg, plan, _, env = recipe_project(tmp_path)
    document = json.loads(plan.read_text())
    document["rows"][0]["driver"]["env"] = {}
    plan.write_text(json.dumps(document))
    result, output = run_recipe(pkg, plan, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert archive_member(output, "pytest.exit").strip() == b"0"


def test_driver_environment_values_keep_spaces_and_equals(tmp_path):
    pkg, plan, log, env = recipe_project(tmp_path)
    document = json.loads(plan.read_text())
    document["rows"][0]["driver"]["env"]["TRACE_TESTBED_LIVE_MODEL"] = "value with spaces=and=equals"
    plan.write_text(json.dumps(document))
    result, _ = run_recipe(pkg, plan, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "TRACE_TESTBED_LIVE_MODEL=value with spaces=and=equals" in log.read_text()


def test_driver_environment_values_keep_trailing_equals(tmp_path):
    pkg, plan, log, env = recipe_project(tmp_path)
    document = json.loads(plan.read_text())
    document["rows"][0]["driver"]["env"]["TRACE_TESTBED_LIVE_MODEL"] = "YWJj="
    plan.write_text(json.dumps(document))
    result, _ = run_recipe(pkg, plan, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "TRACE_TESTBED_LIVE_MODEL=YWJj=" in log.read_text()


def test_every_driver_environment_key_reaches_the_child_unchanged(tmp_path):
    pkg, plan, log, env = recipe_project(tmp_path)
    values = {
        "TRACE_TESTBED_INTERRUPT_CONTROL": "control = first line\nsecond line = same value",
        "TRACE_TESTBED_LIVE_MODEL": "model with spaces=and=equals\nnext line",
        "TRACE_TESTBED_INTERRUPT_TASK_ID": "task = alpha beta\nline two",
        "TRACE_TESTBED_INTERRUPT_FINALIZE_TIMEOUT_SECONDS": " 300 \nseconds=300",
    }
    document = json.loads(plan.read_text())
    document["rows"][0]["driver"]["env"] = values
    plan.write_text(json.dumps(document))

    result, _ = run_recipe(pkg, plan, env)

    assert result.returncode == 0, result.stdout + result.stderr
    record = next(json.loads(line.removeprefix("environment "))
                  for line in log.read_text().splitlines() if line.startswith("environment "))
    for name, value in values.items():
        assert record[name] == value


def test_a_newline_in_a_driver_value_does_not_inject_another_variable(tmp_path):
    pkg, plan, log, env = recipe_project(tmp_path)
    document = json.loads(plan.read_text())
    document["rows"][0]["driver"]["env"]["TRACE_TESTBED_LIVE_MODEL"] = "first\nLD_PRELOAD=/x"
    plan.write_text(json.dumps(document))

    result, _ = run_recipe(pkg, plan, env)

    assert result.returncode == 0, result.stdout + result.stderr
    record = next(json.loads(line.removeprefix("environment "))
                  for line in log.read_text().splitlines() if line.startswith("environment "))
    assert record["LD_PRELOAD"] is None
    assert record["TRACE_TESTBED_LIVE_MODEL"] == "first\nLD_PRELOAD=/x"


def test_the_child_reads_the_archived_plan_from_another_working_directory(tmp_path):
    pkg, plan, log, env = recipe_project(tmp_path)
    output = pkg.parent / "output"
    from tests.capture_row_fixture import CaptureFixture

    fixture = CaptureFixture(pkg, plan, log, env, output, "TEST")
    result = run_capture(fixture, cwd=tmp_path, plan_argument=plan.relative_to(tmp_path))

    assert result.returncode == 0, result.stdout + result.stderr
    record = next(json.loads(line.removeprefix("child-plan "))
                  for line in log.read_text().splitlines() if line.startswith("child-plan "))
    assert record["sha256"] == archive_member(output, "plan_sha256").decode().strip()


def test_the_archive_records_the_exact_plan_digest(tmp_path):
    pkg, plan, _, env = recipe_project(tmp_path)

    result, output = run_recipe(pkg, plan, env)

    assert result.returncode == 0, result.stdout + result.stderr
    assert archive_member(output, "plan_sha256").decode().strip() == hashlib.sha256(plan.read_bytes()).hexdigest()


def test_the_recipe_does_not_require_an_external_sha256sum(tmp_path):
    pkg, plan, _, env = recipe_project(tmp_path)
    unavailable = pkg / "fake-bin" / "sha256sum"
    unavailable.write_text("#!/usr/bin/env bash\nexit 127\n")
    unavailable.chmod(0o755)

    result, output = run_recipe(pkg, plan, env)

    assert result.returncode == 0, result.stdout + result.stderr
    digest, name = (output / "row.sha256").read_text().split()
    assert digest == hashlib.sha256((output / "row.tar.gz").read_bytes()).hexdigest()
    assert name == "row.tar.gz"
