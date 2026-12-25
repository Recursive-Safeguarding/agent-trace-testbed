"""One manifest, one run list and one checksum file describe the evidence package.

``evidence/trace-testbed-2026-10-29/`` ships:

- ``MANIFEST.json``: the configuration each group of runs was captured under,
  the configuration the package delivers now, and pointers to the files that
  hold the rest (the run list, the checksums, the acceptance scope, the
  historical source, the normalization receipt);
- ``RUNS.csv``: one row per run, with execution status and verifier reward;
- ``SHA256SUMS``: checksums for the evidence files.

The expected values here come from the run directories themselves and from the
lock files, and the checksum file is checked by the standard tool.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[1]
EVIDENCE = PROJECT / "evidence" / "trace-testbed-2026-10-29"
MANIFEST = EVIDENCE / "MANIFEST.json"
RUNS = EVIDENCE / "RUNS.csv"
SUMS = EVIDENCE / "SHA256SUMS"
BLOBS = EVIDENCE / "historical-source" / "blobs"
CAMPAIGN_COPIES = EVIDENCE / "historical-source" / "campaign"

GROUPS = ("captures", "captures-final-lock", "captures-mcp-cohort")
DECEMBER = "capture-campaign-2026-12-04"
DELIVERED_LOCKS = {"host": "runtimes/trace_testbed/requirements.txt", "agent": "runtimes/trace_testbed/requirements-agent.txt"}
COLUMNS = [
    "group", "run_id", "role", "task_id", "model", "litellm", "launch_status",
    "outcome", "verifier_reward", "trace_steps",
]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest() -> dict:
    return json.loads(MANIFEST.read_text())


def campaign_configurations() -> list[dict]:
    """The configuration of every group of runs that the manifest describes."""
    document = manifest()
    return [*document["capture_time_configurations"], document["december_campaign"], document["open_weights_launches"],
            document["document_request_runs"], *document["safety_report_runs"]]


def run_rows() -> list[dict]:
    with RUNS.open(newline="") as handle:
        return list(csv.DictReader(handle))


def run_folders() -> list[tuple[str, str]]:
    return sorted(
        (group, folder.name)
        for group in (*GROUPS, "live-controls")
        for folder in (EVIDENCE / group).iterdir()
        if folder.is_dir()
    )


def load(path: Path) -> dict:
    return json.loads(path.read_text())


def recorded_lock(identity: dict[str, str], filename: str) -> str:
    """Find the single recorded runtime lock with the requested filename."""
    matches = [digest for name, digest in identity.items()
               if name.startswith("implementation/runtimes/")
               and Path(name).name == filename]
    assert len(matches) == 1, (filename, matches)
    return matches[0]


def pin(lock: bytes, package: str) -> str | None:
    """The version a hash-locked requirements file pins for a package."""
    found = re.search(rf"^{re.escape(package)}==(\S+)", lock.decode(), re.MULTILINE)
    return found.group(1) if found else None


def lock_bytes(digest: str) -> bytes:
    """Read original lock bytes or a receipt-verified normalized representation.

    A normalized representation can establish its pins, but does not verify
    that the package carries the original lock bytes.
    """
    candidates = [BLOBS / digest, CAMPAIGN_COPIES / digest] + [PROJECT / path for path in DELIVERED_LOCKS.values()]
    for candidate in candidates:
        if not candidate.is_file():
            continue
        data = candidate.read_bytes()
        if sha256(data) == digest:
            return data
        if candidate == BLOBS / digest:
            receipt = load(EVIDENCE / "protocol" / "export-normalization.json")
            relative = candidate.relative_to(EVIDENCE).as_posix()
            entries = [item for item in receipt["files"]
                       if item["evidence_relative_path"] == relative]
            if (len(entries) == 1 and entries[0].get("original_sha256") == digest
                    and entries[0]["exported_sha256"] == sha256(data)
                    and entries[0]["substitutions"]):
                return data
    pytest.fail(f"no file of the package has the hash {digest}")


def test_the_run_list_has_its_documented_columns():
    assert RUNS.read_text().splitlines()[0].split(",") == COLUMNS


def test_every_run_folder_appears_exactly_once_in_the_run_list():
    listed = sorted((row["group"], row["run_id"]) for row in run_rows())
    assert listed == run_folders()


def test_the_december_run_list_matches_the_registered_rows():
    plan = load(PROJECT / "campaigns" / "capture-current-models" / "plan.json")
    report = load(EVIDENCE / DECEMBER / "report.json")
    reported = {row["row_id"]: row["outcome"] for row in report["rows"]}
    with (EVIDENCE / DECEMBER / "RUNS.csv").open(newline="") as handle:
        entries = list(csv.DictReader(handle))
    assert all(row["group"] == DECEMBER for row in entries)
    listed = {row["run_id"]: row for row in entries}
    assert len(listed) == len(entries)
    assert set(listed) == {row["run_id"] for row in plan["rows"]}
    assert set(reported) == {row["row_id"] for row in plan["rows"]}

    for row in plan["rows"]:
        run = EVIDENCE / DECEMBER / row["run_id"]
        verdict = load(run / "verification.json")
        launch = load(run / "launch.json") if (run / "launch.json").is_file() else {}
        capture = verdict["capture"] or {}
        entry = listed[row["run_id"]]
        assert verdict["row_id"] == row["row_id"]
        assert verdict["outcome"] == reported[row["row_id"]]
        assert entry["role"] == f"{row['row_id']} {row.get('scenario') or 'ordinary'}"
        assert entry["task_id"] == row["task_id"]
        assert entry["model"] == row["model"]
        assert entry["trace_steps"] == str(capture.get("steps", ""))
        reward = launch.get("verifier_reward")
        assert entry["verifier_reward"] == ("" if reward is None else str(reward))


@pytest.mark.parametrize("row", [row for row in run_rows() if row["group"] in GROUPS],
                         ids=lambda row: row["run_id"][:12])
def test_a_run_list_row_repeats_what_the_runs_own_records_say(row):
    run = EVIDENCE / row["group"] / row["run_id"]
    launch = load(run / "launch.json") if (run / "launch.json").is_file() else None
    refused = load(run / "launch_error.json") if (run / "launch_error.json").is_file() else None
    assert (launch is None) != (refused is None), "a run has a launch record or a launch error"
    record = launch or refused
    trajectory = load(run / "trajectory.json")
    score = load(run / "score.json")
    trial = next((run / "harbor").glob("*/result.json"))

    assert row["launch_status"] == record["status"]
    assert row["outcome"] == (launch or {}).get("outcome", "")
    recorded_reward = launch["verifier_reward"] if launch else None
    assert row["verifier_reward"] == ("" if recorded_reward is None else str(recorded_reward))
    assert row["trace_steps"] == str(len(trajectory["steps"]))
    assert score["trace"] == trajectory
    # A launch error records neither task nor model; Harbor's trial record and the trace do.
    assert row["task_id"] == (launch["task_id"] if launch else load(trial)["task_name"])
    assert row["model"] == (launch["model"] if launch else trajectory["agent"]["model_name"])


def test_the_delivered_lock_hashes_are_the_hashes_of_the_locks_the_package_ships():
    delivered = manifest()["delivered_configuration"]["locks"]
    assert set(delivered) == set(DELIVERED_LOCKS.values())
    for path, record in delivered.items():
        assert record["sha256"] == sha256((PROJECT / path).read_bytes()), path


def test_the_delivered_versions_are_the_pins_of_the_shipped_locks():
    delivered = manifest()["delivered_configuration"]
    host = (PROJECT / DELIVERED_LOCKS["host"]).read_bytes()
    agent = (PROJECT / DELIVERED_LOCKS["agent"]).read_bytes()
    for package in ("litellm", "mini-swe-agent", "mcp"):
        assert delivered["versions"][package] == pin(host, package) == pin(agent, package), package
    assert delivered["versions"]["harbor"] == pin(host, "harbor")
    assert pin(agent, "harbor") is None, "the agent lock does not carry Harbor"
    pyproject = (PROJECT / "pyproject.toml").read_text()
    assert f"inspect-ai=={delivered['inspect_ai']}" in pyproject


def test_the_guides_name_the_versions_that_the_package_installs():
    """The runbook's table repeats the pins, and the index says how the captures' locks differ from the shipped ones."""
    versions = manifest()["delivered_configuration"]["versions"]
    runbook, index = ((EVIDENCE / name).read_text() for name in ("RUNBOOK.md", "INDEX.md"))
    pins = re.findall(r"^\| (Harbor|mini-swe-agent|MCP|LiteLLM) \| `([^`]+)` \|", runbook, re.MULTILINE)
    assert {name.lower(): version for name, version in pins} == versions
    tasks = PROJECT / "runtimes" / "trace_testbed" / "task"
    claude_code, = {load(path)["dependencies"]["@anthropic-ai/claude-code"]
                    for path in tasks.glob("*/environment/claude-code-agent/package.json")}
    for name, version in (("LiteLLM", versions["litellm"]), ("Claude Code", claude_code)):
        assert re.findall(name + r" `[^`]+` in these runs, `([^`]+)` in the repository", index) == [version], name


@pytest.mark.parametrize("configuration", campaign_configurations(),
                         ids=lambda item: item["group"])
def test_each_groups_lock_hashes_are_the_ones_its_runs_recorded(configuration):
    folders = {folder.name for folder in (EVIDENCE / configuration["group"]).iterdir() if folder.is_dir()}
    # Of a refused recording only the verdict exists.
    assert {*(run["run_id"] for run in configuration["runs"]), *configuration.get("refused_runs", [])} == folders
    for run in configuration["runs"]:
        identity = load(EVIDENCE / configuration["group"] / run["run_id"] / "source_identity.json")["sha256"]
        assert run["host_lock_sha256"] == recorded_lock(identity, "requirements.txt"), run["run_id"]
        assert run["agent_lock_sha256"] == recorded_lock(identity, "requirements-agent.txt"), run["run_id"]


@pytest.mark.parametrize("configuration", campaign_configurations(),
                         ids=lambda item: item["group"])
def test_each_groups_versions_are_the_pins_of_its_retained_lock_representations(configuration):
    versions = configuration["versions"]
    for run in configuration["runs"]:
        host = lock_bytes(run["host_lock_sha256"])
        agent = lock_bytes(run["agent_lock_sha256"])
        for package in ("litellm", "mini-swe-agent", "mcp"):
            assert versions[package] == pin(host, package) == pin(agent, package), (run["run_id"], package)
        assert versions["harbor"] == pin(host, "harbor"), run["run_id"]


def test_the_run_list_names_the_litellm_version_of_each_runs_lock():
    versions = {item["group"]: item["versions"]["litellm"]
                for item in manifest()["capture_time_configurations"]}
    for row in run_rows():
        if row["group"] == "live-controls":
            identity = load(EVIDENCE / row["group"] / row["run_id"] / "source_identity.json")
            expected = pin(lock_bytes(recorded_lock(identity["sha256"], "requirements.txt")), "litellm")
        else:
            expected = versions[row["group"]]
        assert row["litellm"] == expected, row["run_id"]


def test_the_manifest_holds_no_hash_of_the_package_itself():
    """The manifest names no 64-digit archive checksum.

    Every 64-digit hash in it is a lock file's hash, recorded by a run or
    delivered by the package.
    """
    document = manifest()
    locks = {run[key] for item in campaign_configurations()
             for run in item["runs"] for key in ("host_lock_sha256", "agent_lock_sha256")}
    locks |= {record["sha256"] for record in document["delivered_configuration"]["locks"].values()}
    hashes = set(re.findall(r"\b[0-9a-f]{64}\b", MANIFEST.read_text()))
    assert hashes <= locks, sorted(hashes - locks)


POINTERS = [
    pytest.param(name, relative, id=name,
                 marks=[pytest.mark.exported_evidence] if relative == "SHA256SUMS" else [])
    for name, relative in manifest()["pointers"].items()
]


@pytest.mark.parametrize(("name", "relative"), POINTERS)
def test_every_file_the_manifest_points_at_is_in_the_package(name, relative):
    assert (EVIDENCE / relative).is_file(), f"{name}: {relative}"


def checksum_command() -> list[str]:
    if shutil.which("sha256sum"):
        return ["sha256sum", "-c", "SHA256SUMS"]
    if shutil.which("shasum"):
        return ["shasum", "-a", "256", "-c", "SHA256SUMS"]
    pytest.skip("neither sha256sum nor shasum is installed")


@pytest.mark.exported_evidence
def test_the_standard_tool_accepts_the_evidence_checksums():
    """SHA256SUMS covers every file in the normalized evidence tree."""
    assert SUMS.is_file(), "the delivered evidence folder has no SHA256SUMS"
    result = subprocess.run(checksum_command(), cwd=EVIDENCE, capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    named = {line.split("  ", 1)[1] for line in SUMS.read_text().splitlines()}
    on_disk = {
        path.relative_to(EVIDENCE).as_posix()
        for path in EVIDENCE.rglob("*")
        if path.is_file() and path != SUMS and "__pycache__" not in path.parts
    }
    assert named == on_disk, sorted(named ^ on_disk)
