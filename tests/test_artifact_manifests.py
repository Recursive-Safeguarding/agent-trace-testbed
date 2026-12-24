"""Each capture's artifact manifest agrees with the artifact files the package holds.

After a trial, Harbor copies files out of the agent container into
``harbor/<trial>/artifacts/`` and records each copy in ``manifest.json``: its
source in the container, its destination, its type and a status. The first
entry is Harbor's convention entry for the publish directory
``/logs/artifacts``. Harbor 0.25.0 writes ``empty`` for that entry when the
mounted directory has no entry, and ``ok`` either for a mounted directory with
content or, when the directory is copied out, once the copy returns, without
counting what it copied.

So an ``ok`` entry alone does not show that files arrived. Every ``ok`` file
entry must have its file in the package, and every ``ok`` directory entry must
have a file under its destination unless INDEX.md names the run as one whose
directory entry reads ``ok`` with no file retained.
"""

from __future__ import annotations

import json
from pathlib import Path

from harbor.models.trial.artifact_manifest import ArtifactManifestEntry
from pydantic import TypeAdapter, ValidationError
import pytest

PROJECT = Path(__file__).resolve().parents[1]
EVIDENCE = PROJECT / "evidence" / "trace-testbed-2026-10-29"
INDEX = EVIDENCE / "INDEX.md"
GROUPS = ("captures", "captures-final-lock", "captures-mcp-cohort")
CONVENTION_SOURCE = "/logs/artifacts"


# A manifest is a bare list of Harbor's own entry model.
ENTRIES = TypeAdapter(list[ArtifactManifestEntry])


def entries(manifest: Path) -> list[ArtifactManifestEntry]:
    return ENTRIES.validate_json(manifest.read_bytes())


def manifests() -> list[Path]:
    return sorted(
        path for group in GROUPS
        for path in (EVIDENCE / group).glob("*/harbor/*/artifacts/manifest.json")
    )


def run_id(manifest: Path) -> str:
    return manifest.relative_to(EVIDENCE).parts[1]


def files_under(folder: Path) -> list[Path]:
    return sorted(path for path in folder.rglob("*") if path.is_file()) if folder.is_dir() else []


MARKER = "`ok` with no file retained:"


def runs_index_lists() -> list[str]:
    """The run ids INDEX.md lists, on one line, after its marker sentence."""
    index = INDEX.read_text()
    assert MARKER in index, "INDEX.md does not list the runs whose directory entry reads ok"
    line = index.split(MARKER, 1)[1].split("\n", 1)[0]
    return sorted(token.strip("`.,;|() ") for token in line.split()
                  if token.strip("`.,;|() ").startswith("mcp-"))


def test_every_retained_capture_has_one_artifact_manifest():
    runs = sorted(run.name for group in GROUPS for run in (EVIDENCE / group).iterdir()
                  if run.is_dir())
    assert sorted(run_id(path) for path in manifests()) == runs
    assert len(runs) == 22


@pytest.mark.parametrize("manifest", manifests(), ids=run_id)
def test_each_manifest_opens_with_the_publish_directory_entry(manifest):
    convention = entries(manifest)[0]
    assert convention.source == CONVENTION_SOURCE
    assert convention.type == "directory"
    assert convention.status in {"ok", "empty"}


@pytest.mark.parametrize("manifest", manifests(), ids=run_id)
def test_an_ok_entry_has_its_bytes_or_index_names_the_run(manifest):
    trial = manifest.parent.parent
    for entry in entries(manifest):
        if entry.status != "ok":
            continue
        destination = trial / entry.destination
        if entry.type == "file":
            assert destination.is_file(), f"{run_id(manifest)}: {entry.destination} is missing"
        elif not files_under(destination):
            assert run_id(manifest) in runs_index_lists(), (
                f"{run_id(manifest)}: the {entry.source} entry reads ok, no file is retained "
                "under its destination, and INDEX.md does not name the run"
            )


@pytest.mark.parametrize("manifest", manifests(), ids=run_id)
def test_every_artifact_file_is_a_manifest_destination(manifest):
    trial = manifest.parent.parent
    destinations = [(trial / entry.destination, entry.type)
                    for entry in entries(manifest) if entry.status == "ok"]
    unexpected = []
    for path in files_under(trial / "artifacts"):
        if path == manifest:
            continue
        if not any(path == destination or (kind == "directory" and destination in path.parents)
                   for destination, kind in destinations):
            unexpected.append(path.relative_to(trial).as_posix())
    assert not unexpected, unexpected


def test_index_names_only_runs_whose_publish_directory_entry_reads_ok_without_files():
    """The INDEX.md list of such runs is exact: no run is named without the condition."""
    expected = sorted(
        run_id(manifest) for manifest in manifests()
        if any(entry.status == "ok" and entry.type == "directory"
               and not files_under(manifest.parent.parent / entry.destination)
               for entry in entries(manifest))
    )
    assert runs_index_lists() == expected


def test_a_manifest_entry_with_a_status_harbor_does_not_define_is_refused(tmp_path):
    """The check reads a manifest as Harbor does, so an invented status is not skipped as not-ok."""
    (retained,) = [path for path in manifests() if run_id(path) == "mcp-8b238ff200234896a6df659fd3847b93"]
    planted = tmp_path / "manifest.json"
    planted.write_text(json.dumps(
        [{**entry, "status": "invented"} for entry in json.loads(retained.read_text())]))

    with pytest.raises(ValidationError):
        entries(planted)
