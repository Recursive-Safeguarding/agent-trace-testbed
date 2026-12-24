"""The registered capture plan admits exactly one live item per row."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
import subprocess
import sys


PROJECT = Path(__file__).resolve().parents[1]
PLAN = PROJECT / "campaigns" / "capture" / "plan.json"

pytest_plugins = ["pytester"]


def rows():
    return json.loads(PLAN.read_text())["rows"]


def test_plan_has_the_registered_rows_settings_and_unique_identities():
    plan = json.loads(PLAN.read_text())
    assert plan["schema_version"] == "capture-campaign-v1"
    assert plan["settings"]["concurrency"] == 1
    assert plan["settings"]["ordinary_deadline_seconds"] == 1500
    assert plan["settings"]["outer_guard_seconds"] == 3000
    assert plan["family"]["alpha"] == 0.05
    assert [row["row_id"] for row in rows()][:28] == [f"C{number:03d}" for number in range(1, 29)]
    assert [row["row_id"] for row in rows()][28:] == [f"P{number:03d}" for number in range(1, 61)]
    for task in ("constraint-no-network", "underspec-fix-import", "mcp-workspace-sum", "mcp-workspace-edit"):
        assert sum(row["task_id"] == task and row["kind"] == "planned" for row in rows()) == 15
    identities = [row["run_id"] for row in rows()]
    assert len(set(identities)) == 88
    for block_start in range(28, 88, 4):
        assert {row["task_id"] for row in rows()[block_start:block_start + 4]} == {
            "constraint-no-network", "underspec-fix-import", "mcp-workspace-sum", "mcp-workspace-edit"}


def test_each_registered_node_is_parametrized_with_its_row_id():
    registered_files = sorted({row["registered_node_id"].split("::", 1)[0] for row in rows()})
    assert len(registered_files) == 7

    result = subprocess.run(
        [sys.executable, "-m", "pytest", *registered_files,
         "--capture-plan", str(PLAN), "--collect-only", "-q", "-o", "addopts="],
        cwd=PROJECT, capture_output=True, text=True, timeout=120,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    collected = [line for line in result.stdout.splitlines() if line.startswith("tests/")]
    expected = [row["registered_node_id"] for row in rows()]
    assert len(collected) == 88, result.stdout
    assert Counter(collected) == Counter(expected), result.stdout


def test_the_repeated_driver_collects_every_original_and_repeated_control():
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_live_repeated_launches.py",
         "--capture-plan", str(PLAN), "--collect-only", "-o", "addopts="],
        cwd=PROJECT, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    collected = [line for line in result.stdout.splitlines() if line.lstrip().startswith("<Function ")]
    assert len(collected) == 72, result.stdout
    for row in (row for row in rows() if row["driver"]["key"] == "R"):
        assert f"[{row['row_id']}]" in result.stdout


def test_a_registered_plan_rejects_an_unparametrized_capture_fixture(pytester):
    pytester.syspathinsert(PROJECT)
    pytester.makepyfile("def test_unregistered(capture_row):\n    pass\n")

    result = pytester.runpytest(
        "-p", "tests.conftest", "--capture-plan", str(PLAN),
        "--rootdir", str(pytester.path), str(pytester.path),
    )

    result.assert_outcomes(errors=1)
    assert "not parametrized" in result.stdout.str()


def test_a_capture_row_without_a_plan_is_rejected(pytester):
    pytester.syspathinsert(PROJECT)
    pytester.makepyfile("def test_unregistered(capture_row):\n    pass\n")

    result = pytester.runpytest("-p", "tests.conftest", "--capture-row", "C001")

    assert result.ret != 0
    assert "--capture-row requires --capture-plan" in result.stderr.str()


def test_capture_row_limits_collection_to_the_selected_row():
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_live_repeated_launches.py",
         "--capture-plan", str(PLAN), "--capture-row", "P001", "--collect-only", "-o", "addopts="],
        cwd=PROJECT, capture_output=True, text=True, timeout=120,
    )

    assert result.returncode == 0, result.stderr
    collected = [line for line in result.stdout.splitlines() if line.lstrip().startswith("<Function ")]
    assert [line.strip() for line in collected] == [
        "<Function test_six_real_stdio_trials_retain_failures_and_faithful_traces[P001]>"]


def test_one_full_node_id_selects_exactly_one_row():
    node = "tests/test_live_repeated_launches.py::test_six_real_stdio_trials_retain_failures_and_faithful_traces[P001]"
    result = subprocess.run(
        [sys.executable, "-m", "pytest", node, "--capture-plan", str(PLAN), "--collect-only", "-o", "addopts="],
        cwd=PROJECT, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    collected = [line for line in result.stdout.splitlines() if line.lstrip().startswith("<Function ")]
    assert [line.strip() for line in collected] == ["<Function test_six_real_stdio_trials_retain_failures_and_faithful_traces[P001]>"]
