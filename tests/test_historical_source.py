"""Check historical source identities against the available bytes.

Each capture's source_identity.json names implementation files by SHA-256.
The historical-source directory stores recovered bytes by hash. The verifier
reports identities that are unresolved or recorded as not included.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import pytest

import shutil
import subprocess
import sys

PROJECT = Path(__file__).resolve().parents[1]
EVIDENCE = PROJECT / "evidence" / "trace-testbed-2026-10-29"
VERIFY = PROJECT / "scripts" / "verify_historical_source.py"


def run_verify(evidence_root: Path) -> subprocess.CompletedProcess:
    runs = evidence_root / "RUNS.csv"
    if not runs.exists():
        # A package's run list names the runs it retains; a test package's
        # names the run folders the test made.
        rows = ["group,run_id"] + sorted(
            f"{path.parent.name},{path.name}"
            for path in evidence_root.glob("*/mcp-*") if path.is_dir())
        runs.write_text("\n".join(rows) + "\n")
    return subprocess.run(
        [sys.executable, str(VERIFY), str(evidence_root)],
        capture_output=True, text=True, timeout=300,
    )


def normalized_evidence_package(tmp_path: Path) -> tuple[Path, Path, Path]:
    """A package with a normalized task snapshot and a normalized source blob."""
    root = tmp_path / "package" / "evidence" / "trace-testbed-2026-10-29"
    run_id = "mcp-" + "c" * 32
    capture = root / "captures" / run_id
    task = capture / "source/task/example/tests/test.sh"
    task.parent.mkdir(parents=True)
    original_task, delivered_task = b"original task\n", b"normalized task\n"
    original_blob, delivered_blob = b"original source\n", b"normalized source\n"
    task_hash = hashlib.sha256(original_task).hexdigest()
    blob_hash = hashlib.sha256(original_blob).hexdigest()
    task.write_bytes(delivered_task)
    blobs = root / "historical-source/blobs"
    blobs.mkdir(parents=True)
    blob = blobs / blob_hash
    blob.write_bytes(delivered_blob)
    (root / "historical-source/manifest.json").write_text(json.dumps({
        "blobs": {blob_hash: {"paths": ["implementation/example.py"]}},
        "not_included_in_export": {}, "unresolved": {},
    }))
    identity = {"sha256": {"implementation/example.py": blob_hash,
                            "task/example/tests/test.sh": task_hash}}
    (capture / "source_identity.json").write_text(json.dumps(identity))
    control = root / "live-controls" / ("mcp-" + "e" * 32)
    control.mkdir(parents=True)
    (control / "source_identity.json").write_text(json.dumps({
        "sha256": {"implementation/example.py": blob_hash}}))
    receipt = root / "protocol/export-normalization.json"
    receipt.parent.mkdir(parents=True)
    receipt.write_text(json.dumps({"files": [
        {"evidence_relative_path": task.relative_to(root).as_posix(),
         "original_sha256": task_hash,
         "exported_sha256": hashlib.sha256(delivered_task).hexdigest(),
         "substitutions": [{"kind": "historical_label", "count": 1, "new": "normalized"}]},
        {"evidence_relative_path": blob.relative_to(root).as_posix(),
         "original_sha256": blob_hash,
         "exported_sha256": hashlib.sha256(delivered_blob).hexdigest(),
         "substitutions": [{"kind": "historical_label", "count": 1, "new": "normalized"}]},
    ]}))
    return root, task, blob


def test_normalized_task_and_blob_are_named_without_claiming_original_bytes(tmp_path):
    root, _, _ = normalized_evidence_package(tmp_path)

    result = run_verify(root)

    report = json.loads(result.stdout)
    assert (result.returncode, report["resolved"], report["complete"]) == (0, True, False)
    assert report["verified_from_bytes"] == {"captures": 0, "live_controls": 0}
    assert report["withheld"] == 3
    assert all(item["reason"] == "original bytes withheld; normalized copy delivered"
               and len(item["delivered_sha256"]) == 64 for item in report["not_included"])


@pytest.mark.parametrize("part", ["task", "blob"])
def test_a_tampered_normalized_copy_is_unresolved(tmp_path, part):
    root, task, blob = normalized_evidence_package(tmp_path)
    (task if part == "task" else blob).write_bytes(b"changed after normalization\n")

    result = run_verify(root)

    report = json.loads(result.stdout)
    assert result.returncode == 1
    assert report["resolved"] is False
    assert any(item.get("path") == ("task/example/tests/test.sh" if part == "task"
                                    else "implementation/example.py")
               for item in report["unresolved"])


def test_a_receipt_with_the_wrong_original_hash_cannot_resolve_a_blob(tmp_path):
    root, _, blob = normalized_evidence_package(tmp_path)
    receipt_path = root / "protocol/export-normalization.json"
    receipt = json.loads(receipt_path.read_text())
    record = next(item for item in receipt["files"]
                  if item["evidence_relative_path"] == blob.relative_to(root).as_posix())
    record["original_sha256"] = "0" * 64
    receipt_path.write_text(json.dumps(receipt))

    result = run_verify(root)

    assert result.returncode == 1
    assert any(item.get("path") == "implementation/example.py"
               for item in json.loads(result.stdout)["unresolved"])


def test_every_identity_the_retained_runs_name_resolves():
    """Each launch-time identity resolves to bytes, or to an entry the manifest withholds."""
    result = run_verify(EVIDENCE)
    report = json.loads(result.stdout)
    assert report["unresolved"] == [], report["unresolved"]
    assert (report["resolved"], result.returncode) == (True, 0), report


@pytest.mark.exported_evidence
def test_the_delivered_blobs_exclude_the_withheld_ones():
    manifest = json.loads(
        (EVIDENCE / "historical-source" / "manifest.json").read_text())
    blobs = EVIDENCE / "historical-source" / "blobs"
    assert {blob.name for blob in blobs.iterdir()}.isdisjoint(manifest["not_included_in_export"])


def test_present_blobs_have_recorded_identities():
    manifest = json.loads(
        (EVIDENCE / "historical-source" / "manifest.json").read_text())
    blobs = EVIDENCE / "historical-source" / "blobs"
    present = {blob.name for blob in blobs.iterdir()} if blobs.is_dir() else set()
    recorded = set(manifest["blobs"]) | {sha for _, _, sha in live_control_identities()}
    for name in present:
        assert name in recorded, f"{name} has no recorded identity"


def test_the_verifier_names_not_included_identities(tmp_path):
    """Listed identities without blobs are reported as not included."""
    root = tmp_path / "evidence"
    capture = root / "captures" / "mcp-039b376c216c49c99210bb3bb6347897"
    capture.mkdir(parents=True)
    shutil.copyfile(
        EVIDENCE / "captures" / "mcp-039b376c216c49c99210bb3bb6347897"
        / "source_identity.json",
        capture / "source_identity.json",
    )
    shutil.copytree(EVIDENCE / "historical-source", root / "historical-source")
    (root / "protocol").mkdir()
    shutil.copyfile(EVIDENCE / "protocol/export-normalization.json",
                    root / "protocol/export-normalization.json")
    manifest = json.loads((root / "historical-source" / "manifest.json").read_text())
    for name in manifest["not_included_in_export"]:
        (root / "historical-source" / "blobs" / name).unlink(missing_ok=True)
    identities = json.loads((capture / "source_identity.json").read_text())["sha256"]
    withheld = {sha for name, sha in identities.items()
                if name.startswith("implementation/")
                and sha in manifest["not_included_in_export"]}
    assert withheld, "the copied capture names no withheld identity"
    result = run_verify(root)
    report = json.loads(result.stdout)
    excluded = {item["sha256"] for item in report["not_included"]}
    receipt = json.loads((root / "protocol/export-normalization.json").read_text())
    normalized = {item["original_sha256"] for item in receipt["files"]
                  if item["evidence_relative_path"].startswith("historical-source/blobs/")
                  and "original_sha256" in item}
    implementations = {sha for name, sha in identities.items() if name.startswith("implementation/")}
    assert excluded == withheld | (implementations & normalized), report["not_included"]
    for item in report["not_included"]:
        if item["sha256"] in withheld:
            assert item["reason"] == manifest["not_included_in_export"][item["sha256"]]["reason"]
        else:
            assert item["reason"] == "original bytes withheld; normalized copy delivered"
    # This capture's identities resolve or are named; none reads as missing.
    assert not any(item["reason"] == "blob file missing"
                   for item in report["unresolved"]), report["unresolved"]


@pytest.mark.parametrize("group", ["captures", "captures-final-lock", "captures-mcp-cohort"])
def test_the_verification_command_fails_on_an_unresolvable_identity(tmp_path, group):
    root = tmp_path / "evidence"
    capture = root / group / "mcp-test0000000000000000000000000000ff"
    capture.mkdir(parents=True)
    identities = json.loads(
        (EVIDENCE / "captures" / "mcp-039b376c216c49c99210bb3bb6347897"
         / "source_identity.json").read_text())
    entry = next(key for key in identities["sha256"] if key.startswith("implementation/"))
    identities["sha256"][entry] = "0" * 64  # an identity with no recoverable bytes
    (capture / "source_identity.json").write_text(json.dumps(identities))
    shutil.copytree(EVIDENCE / "historical-source", root / "historical-source")
    result = run_verify(root)
    assert result.returncode == 1, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report["resolved"] is False
    assert any(
        item["path"] == entry and item["sha256"] == "0" * 64
        and item["reason"] == "no manifest entry"
        for item in report["unresolved"]
    ), report


def live_control_identities() -> list[tuple[str, str, str]]:
    return sorted(
        (path.parent.name, name, sha)
        for path in (EVIDENCE / "live-controls").glob("*/source_identity.json")
        for name, sha in json.loads(path.read_text())["sha256"].items()
    )


def test_the_verifier_accounts_for_every_live_control_identity():
    """Each identity a live control names resolves to bytes in the package or is named as a gap."""
    report = json.loads(run_verify(EVIDENCE).stdout)
    manifest = json.loads((EVIDENCE / "historical-source" / "manifest.json").read_text())
    receipt = json.loads((EVIDENCE / "protocol" / "export-normalization.json").read_text())
    normalized = {item["original_sha256"] for item in receipt["files"]
                  if item["evidence_relative_path"].startswith("historical-source/blobs/")
                  and "original_sha256" in item}
    identities = live_control_identities()
    assert report["checked"]["live_controls"] == len(identities) > 0
    gaps = {(item["run_id"], item["path"], item["sha256"])
            for item in report["unresolved"] + report["not_included"]}
    for run_id, name, sha in identities:
        if (run_id, name, sha) in gaps:
            assert (sha in manifest["not_included_in_export"] or sha in manifest["unresolved"]
                    or sha in normalized)


def test_the_verifier_fails_on_a_live_control_identity_without_bytes(tmp_path):
    root = tmp_path / "evidence"
    control = root / "live-controls" / ("mcp-" + "e" * 32)
    control.mkdir(parents=True)
    identity = {"repository": {"commit": "0" * 40, "clean": True},
                "sha256": {"task/constraint-no-network/tests/test.sh": "1" * 64}}
    (control / "source_identity.json").write_text(json.dumps(identity))
    capture = root / "captures" / "mcp-039b376c216c49c99210bb3bb6347897"
    capture.mkdir(parents=True)
    shutil.copyfile(EVIDENCE / "captures" / capture.name / "source_identity.json",
                    capture / "source_identity.json")
    shutil.copytree(EVIDENCE / "historical-source", root / "historical-source")

    result = run_verify(root)

    assert result.returncode == 1, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert {"run_id": control.name, "path": "task/constraint-no-network/tests/test.sh",
            "sha256": "1" * 64, "reason": "no bytes in the package"} in report["unresolved"]


def test_a_live_control_identity_resolves_only_to_bytes_inside_the_package(tmp_path):
    """The package's own file stands for an identity only when the identity's path,
    resolved with its symlinks, stays inside the package; a file outside it with the
    recorded hash identifies nothing the package carries. A private package in
    tmp_path, with one file outside it."""
    outside = tmp_path / "outside.py"
    outside.write_text("print('outside')\n")
    package = tmp_path / "package"
    inside = package / "rs_scoring" / "inside.py"
    task_file = package / "runtimes" / "trace_testbed" / "task" / "t" / "task.toml"
    for path, text in ((inside, "print('inside')\n"), (task_file, "[metadata]\n")):
        path.parent.mkdir(parents=True)
        path.write_text(text)
    (package / "linked.py").symlink_to(outside)
    (task_file.parent / "linked.sh").symlink_to(outside)
    (task_file.parent / "implementation.py").symlink_to(inside)
    evidence = package / "evidence" / "trace-testbed-2026-10-29"
    capture = evidence / "captures" / ("mcp-" + "c" * 32)
    capture.mkdir(parents=True)
    (capture / "source_identity.json").write_text(json.dumps({"sha256": {}}))
    (evidence / "historical-source").mkdir()
    (evidence / "historical-source" / "manifest.json").write_text("{}")

    def sha(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    leaving = {
        "implementation/../outside.py": sha(outside),
        f"implementation/{outside}": sha(outside),
        "implementation/linked.py": sha(outside),
        "task/../../../../outside.py": sha(outside),
        "task/../../../rs_scoring/inside.py": sha(inside),
        "task/t/implementation.py": sha(inside),
        "task/t/../t/task.toml": sha(task_file),
        # Only the task tree's link to the outside file has this hash.
        "task/t/copied.sh": sha(outside),
    }
    staying = {
        "implementation/rs_scoring/inside.py": sha(inside),
        "implementation/rs_scoring/../rs_scoring/inside.py": sha(inside),
        "task/t/task.toml": sha(task_file),
        "task/other/task.toml": sha(task_file),
    }
    control = evidence / "live-controls" / ("mcp-" + "e" * 32)
    control.mkdir(parents=True)
    (control / "source_identity.json").write_text(json.dumps({"sha256": {**leaving, **staying}}))

    result = run_verify(evidence)

    report = json.loads(result.stdout)
    assert {item["path"]: item["reason"] for item in report["unresolved"]
            if item["run_id"] == control.name} == dict.fromkeys(leaving, "no bytes in the package")
    assert report["checked"]["live_controls"] == len(leaving) + len(staying)
    assert result.returncode == 1


def test_a_recovered_blob_resolves_only_inside_the_package(tmp_path):
    """A blob named by its digest stands for an identity only when it resolves, symlinks
    included, inside the package: a blob that links to a file outside it is unresolved for
    a capture and for a live control, and a blob of the package's own still resolves. A
    private package in tmp_path, with the linked files outside it."""
    outside = tmp_path / "outside"
    outside.mkdir()
    evidence = tmp_path / "package" / "evidence" / "trace-testbed-2026-10-29"
    blobs = evidence / "historical-source" / "blobs"
    blobs.mkdir(parents=True)

    def blob(name: str, text: str, linked: bool) -> str:
        source = (outside if linked else blobs) / name
        source.write_text(text)
        sha = hashlib.sha256(source.read_bytes()).hexdigest()
        if linked:
            (blobs / sha).symlink_to(source)
        else:
            source.rename(blobs / sha)
        return sha

    captured_out, captured_in = blob("a.py", "a = 1\n", True), blob("b.py", "b = 2\n", False)
    live_out, live_in = blob("c.py", "c = 3\n", True), blob("d.py", "d = 4\n", False)
    (evidence / "historical-source" / "manifest.json").write_text(json.dumps({"blobs": {
        sha: {"paths": [name]} for sha, name in ((captured_out, "implementation/a.py"),
                                                  (captured_in, "implementation/b.py"))}}))
    for group, run_id, identity in (
            ("captures", "mcp-" + "c" * 32, {"implementation/a.py": captured_out,
                                              "implementation/b.py": captured_in}),
            ("live-controls", "mcp-" + "e" * 32, {"implementation/c.py": live_out,
                                                   "implementation/d.py": live_in})):
        (evidence / group / run_id).mkdir(parents=True)
        (evidence / group / run_id / "source_identity.json").write_text(
            json.dumps({"sha256": identity}))

    result = run_verify(evidence)

    report = json.loads(result.stdout)
    assert {item["path"]: item["reason"] for item in report["unresolved"]} == {
        "implementation/a.py": "blob resolves outside the package",
        "implementation/c.py": "no bytes in the package"}
    assert report["checked"] == {"captures": 2, "live_controls": 2}
    assert (report["resolved"], result.returncode) == (False, 1)


def test_index_states_the_counts_the_manifest_gives():
    """INDEX.md's sentence about the historical-source manifest states the counts the manifest and the retained runs give."""
    manifest = json.loads((EVIDENCE / "historical-source" / "manifest.json").read_text())
    withheld = set(manifest["not_included_in_export"])
    recovered = set(manifest["blobs"])
    shipped = recovered - withheld
    captures = list(EVIDENCE.glob("captures*/*/source_identity.json"))
    named = {sha for path in captures
             for key, sha in json.loads(path.read_text())["sha256"].items()
             if key.startswith("implementation/")}
    identities = live_control_identities()
    pairs = {(name, sha) for _, name, sha in identities}
    withheld_pairs = {(name, sha) for name, sha in pairs if sha in withheld}
    row = next(line for line in (EVIDENCE / "INDEX.md").read_text().splitlines()
               if "historical-source/manifest.json" in line)
    stated = [int(number) for number in re.findall(r"\d+", row.replace("SHA-256", ""))]
    assert stated == [
        len(recovered), len(shipped), len(recovered & withheld),
        len(captures), len(named), len(named & shipped), len(named - shipped),
        len({run_id for run_id, _, _ in identities}),
        len(pairs), len(pairs) - len(withheld_pairs), len(withheld_pairs),
    ], row


CAPTURE = "mcp-039b376c216c49c99210bb3bb6347897"


def package_with_one_capture(tmp_path: Path, identities: dict | None = None) -> Path:
    """A package root holding one retained capture, its run list and the historical source."""
    root = tmp_path / "package" / "evidence" / "trace-testbed-2026-10-29"
    shutil.copytree(EVIDENCE / "captures" / CAPTURE, root / "captures" / CAPTURE)
    shutil.copytree(EVIDENCE / "historical-source", root / "historical-source")
    (root / "protocol").mkdir()
    shutil.copyfile(EVIDENCE / "protocol/export-normalization.json",
                    root / "protocol/export-normalization.json")
    if identities is not None:
        (root / "captures" / CAPTURE / "source_identity.json").write_text(json.dumps(identities))
    return root


def test_a_listed_run_whose_identity_names_no_implementation_fails(tmp_path):
    root = package_with_one_capture(tmp_path, {"sha256": {}})
    result = run_verify(root)
    report = json.loads(result.stdout)
    assert (report["resolved"], result.returncode) == (False, 1), report
    assert {"run_id": CAPTURE, "path": "source_identity.json",
            "reason": "names no implementation file"} in report["unresolved"], report


def test_a_run_the_run_list_names_without_an_identity_fails(tmp_path):
    root = package_with_one_capture(tmp_path)
    missing = "mcp-" + "a" * 32
    (root / "RUNS.csv").write_text(f"group,run_id\ncaptures,{CAPTURE}\ncaptures,{missing}\n")
    result = run_verify(root)
    report = json.loads(result.stdout)
    assert result.returncode == 1, report
    assert {"run_id": missing, "path": f"captures/{missing}/source_identity.json",
            "reason": "the run list names it but no source identity is retained"} in report["unresolved"]


def test_an_identity_of_a_run_the_run_list_omits_fails(tmp_path):
    root = package_with_one_capture(tmp_path)
    (root / "RUNS.csv").write_text("group,run_id\n")
    result = run_verify(root)
    report = json.loads(result.stdout)
    assert result.returncode == 1, report
    assert {"run_id": CAPTURE, "path": f"captures/{CAPTURE}/source_identity.json",
            "reason": "the run list does not name this run"} in report["unresolved"]


def test_a_capture_task_file_that_differs_from_its_identity_fails(tmp_path):
    root = package_with_one_capture(tmp_path)
    identities = json.loads((root / "captures" / CAPTURE / "source_identity.json").read_text())["sha256"]
    task_entry = next(name for name in sorted(identities) if name.startswith("task/"))
    retained = root / "captures" / CAPTURE / "source" / task_entry
    retained.write_bytes(retained.read_bytes() + b"\n# changed after the run\n")
    result = run_verify(root)
    report = json.loads(result.stdout)
    assert result.returncode == 1, report
    assert {"run_id": CAPTURE, "path": task_entry, "sha256": identities[task_entry],
            "reason": "the retained task file has other bytes"} in report["unresolved"], report


def test_the_report_separates_identities_verified_from_bytes_from_withheld_ones():
    """A clean check still says that the withheld identities were not verified from bytes."""
    report = json.loads(run_verify(EVIDENCE).stdout)
    withheld = {"captures": 0, "live_controls": 0}
    for item in report["not_included"]:
        group = "live_controls" if (EVIDENCE / "live-controls" / item["run_id"]).is_dir() else "captures"
        withheld[group] += 1
    for group in ("captures", "live_controls"):
        assert report["verified_from_bytes"][group] + withheld[group] == report["checked"][group], report
    assert report["withheld"] == len(report["not_included"])


@pytest.mark.exported_evidence
def test_the_delivered_package_withholds_the_identities_its_manifest_lists():
    report = json.loads(run_verify(EVIDENCE).stdout)
    assert report["withheld"] > 0 and report["complete"] is False, report


def test_a_capture_task_file_that_is_missing_is_named_as_missing(tmp_path):
    root = package_with_one_capture(tmp_path)
    identities = json.loads((root / "captures" / CAPTURE / "source_identity.json").read_text())["sha256"]
    task_entry = next(name for name in sorted(identities) if name.startswith("task/"))
    retained = root / "captures" / CAPTURE / "source" / task_entry
    retained.rename(tmp_path / "set-aside")
    result = run_verify(root)
    report = json.loads(result.stdout)
    assert result.returncode == 1, report
    assert {"run_id": CAPTURE, "path": task_entry, "sha256": identities[task_entry],
            "reason": "the retained task file is missing"} in report["unresolved"], report


POPULATIONS = ["captures", "live-controls"]
CONTROL = "mcp-" + "e" * 32


def held_implementation() -> tuple[str, str]:
    """An implementation identity of the retained capture whose blob the package holds."""
    record = json.loads((EVIDENCE / "captures" / CAPTURE / "source_identity.json").read_text())
    return next((name, sha) for name, sha in sorted(record["sha256"].items())
                if name.startswith("implementation/")
                and (EVIDENCE / "historical-source" / "blobs" / sha).is_file())


def package_with_identity(tmp_path: Path, group: str, name: str, sha: object) -> tuple[Path, str]:
    """A one-capture package whose `group` run (the capture, or a live control)
    names one more identity, `name` with digest `sha`. The run's other
    identity is one whose bytes the package holds, so its only problem is
    that entry. Returns the package's evidence root and the run's id."""
    root = package_with_one_capture(tmp_path)
    identity_path = root / "captures" / CAPTURE / "source_identity.json"
    record = json.loads(identity_path.read_text())
    if group == "captures":
        record["sha256"][name] = sha
        identity_path.write_text(json.dumps(record))
        return root, CAPTURE
    held_name, held_sha = held_implementation()
    (root / "live-controls" / CONTROL).mkdir(parents=True)
    (root / "live-controls" / CONTROL / "source_identity.json").write_text(
        json.dumps({"sha256": {held_name: held_sha, name: sha}}))
    return root, CONTROL


@pytest.mark.parametrize("group", POPULATIONS)
def test_a_null_digest_is_reported_for_a_capture_and_for_a_live_control(tmp_path, group):
    """A missing file reads as `None` and a null digest is `None` too: neither may count as verified."""
    name = "task/absent/tests/test.sh"
    root, run_id = package_with_identity(tmp_path, group, name, None)

    result = run_verify(root)

    assert result.returncode == 1, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert {"run_id": run_id, "path": name, "sha256": None,
            "reason": "the recorded SHA-256 is not 64 hexadecimal characters"} in report["unresolved"]


@pytest.mark.parametrize("group", POPULATIONS)
def test_an_identity_in_no_known_namespace_is_reported(tmp_path, group):
    """The digest is one whose bytes the package holds: only the name is wrong."""
    _, held_sha = held_implementation()
    name = "implementation-misspelled/absent.py"
    root, run_id = package_with_identity(tmp_path, group, name, held_sha)

    result = run_verify(root)

    assert result.returncode == 1, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert {"run_id": run_id, "path": name, "sha256": held_sha,
            "reason": "names neither an implementation file nor a task file"} in report["unresolved"]


def test_a_recovered_blob_whose_bytes_do_not_hash_to_its_name_is_unresolved(tmp_path):
    """The blob is stored under its digest; overwritten, its bytes hash to something else."""
    name, sha = held_implementation()
    root = package_with_one_capture(tmp_path)
    (root / "historical-source" / "blobs" / sha).write_bytes(b"changed\n")

    result = run_verify(root)

    assert result.returncode == 1, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert {"run_id": CAPTURE, "path": name, "sha256": sha,
            "reason": "blob hashes to " + hashlib.sha256(b"changed\n").hexdigest()
            } in report["unresolved"]


@pytest.mark.parametrize("escape", ["symlink", "traversal"])
def test_a_capture_task_file_must_lie_in_that_captures_task_snapshot(tmp_path, escape):
    """Matching bytes outside the capture's own snapshot do not count as retained."""
    root = package_with_one_capture(tmp_path)
    identity_path = root / "captures" / CAPTURE / "source_identity.json"
    record = json.loads(identity_path.read_text())
    task_entry = next(name for name in sorted(record["sha256"]) if name.startswith("task/"))
    retained = root / "captures" / CAPTURE / "source" / task_entry
    outside = tmp_path / "outside-copy"
    outside.write_bytes(retained.read_bytes())
    if escape == "symlink":
        retained.unlink()
        retained.symlink_to(outside)
        name = task_entry
    else:
        depth = 64  # enough to climb to the filesystem root from any temporary folder
        name = "task/" + "../" * depth + str(outside).lstrip("/")
        record["sha256"][name] = record["sha256"][task_entry]
        identity_path.write_text(json.dumps(record))
    result = run_verify(root)
    report = json.loads(result.stdout)
    assert result.returncode == 1, report
    assert any(item["path"] == name and item["reason"] ==
               "the retained task file lies outside this capture's task snapshot"
               for item in report["unresolved"]), report
