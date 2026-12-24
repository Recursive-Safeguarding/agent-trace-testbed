"""The export-normalization receipt and the evidence folder it describes.

The receipt ``evidence/trace-testbed-2026-10-29/protocol/export-normalization.json`` names
the files whose delivered bytes differ from their source bytes, with the
SHA-256 of the delivered bytes. A check that is true only of the folder as
delivered carries the ``exported_evidence`` marker and does not infer the form of
the folder from its bytes.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
EVIDENCE = PROJECT / "evidence" / "trace-testbed-2026-10-29"
RECEIPT = EVIDENCE / "protocol" / "export-normalization.json"


def receipt() -> dict:
    return json.loads(RECEIPT.read_text())


def files_not_as_delivered() -> list[str]:
    """The receipt's files that are missing or hold other bytes than the delivered ones."""
    return [
        entry["evidence_relative_path"] for entry in receipt()["files"]
        if not (EVIDENCE / entry["evidence_relative_path"]).is_file()
        or hashlib.sha256((EVIDENCE / entry["evidence_relative_path"]).read_bytes()).hexdigest()
        != entry["exported_sha256"]
    ]
