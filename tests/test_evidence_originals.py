"""The export-normalization receipt describes the files it covers.

``protocol/export-normalization.json`` names each evidence or metadata file whose delivered
bytes differ from its source bytes: the literal substitutions applied
and, for the Claude Code session logs, the request bodies and attachments
reduced to their identity fields, with the SHA-256 of the delivered bytes.
The checks of the delivered bytes carry the ``exported_evidence`` marker.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tests.evidence_tree import files_not_as_delivered

PROJECT = Path(__file__).resolve().parents[1]
EVIDENCE = PROJECT / "evidence" / "trace-testbed-2026-10-29"
RECEIPT = EVIDENCE / "protocol" / "export-normalization.json"


def receipt() -> dict:
    return json.loads(RECEIPT.read_text())


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_the_receipt_totals_equal_the_sums_of_its_entries():
    """The receipt's totals equal the sums of its per-file entries."""
    document = receipt()
    assert document["files"], "the receipt names no file"
    counts = document["counts"]
    assert counts["files"] == len(document["files"]), counts
    assert counts["literal_occurrences"] == sum(
        substitution["count"]
        for entry in document["files"]
        for substitution in entry["substitutions"]
    ), counts


@pytest.mark.exported_evidence
def test_every_receipt_file_holds_its_delivered_bytes():
    assert files_not_as_delivered() == []


SESSION_LOG = "*/harbor/*/agent/sessions/projects/-work/*.jsonl"


def reduced_events(path: Path) -> dict[str, int]:
    """The reduced events of one delivered session log, by type, after checking each holds only identity fields."""
    target = {"api-request-blob", "api-request-shape", "attachment"}
    counts: dict[str, int] = {}
    for raw in path.read_bytes().splitlines():
        event = json.loads(raw)
        assert event.get("type") not in target
        retained = event.get("retained_fields", {})
        if retained.get("type") in target:
            assert set(event) == {"retained_fields"}
            assert set(retained) <= {"type", "sessionId", "uuid", "parentUuid", "timestamp"}
            kind = retained["type"]
            counts[kind] = counts.get(kind, 0) + 1
    return counts


@pytest.mark.exported_evidence
def test_exported_session_reductions_match_the_delivered_files():
    """The delivered session logs keep no request body or attachment beyond its identity fields."""
    cohort = sorted(EVIDENCE.glob(f"captures-mcp-cohort/{SESSION_LOG}"))
    campaign = sorted(EVIDENCE.glob(f"capture-campaign/{SESSION_LOG}"))
    reductions = {entry["evidence_relative_path"]: entry
                  for entry in receipt()["session_event_reductions"]}
    assert (len(cohort), len(campaign)) == (6, 43)
    assert set(reductions) == {path.relative_to(EVIDENCE).as_posix() for path in cohort + campaign}
    for path in cohort + campaign:
        entry = reductions[path.relative_to(EVIDENCE).as_posix()]
        assert sha256(path.read_bytes()) == entry["exported_sha256"]
        assert reduced_events(path) == entry["events_by_type"]
    for path in cohort:
        assert reduced_events(path) == {"api-request-blob": 4, "api-request-shape": 2, "attachment": 19}
