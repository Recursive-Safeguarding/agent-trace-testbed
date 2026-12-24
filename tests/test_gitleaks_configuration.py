"""Only the two recorded module hashes qualify in source identity files.

The generic API key rule can match a SHA-256 value recorded under a path containing
the word token. Check the identities against the actual module bytes in each
campaign and keep the default rules everywhere else.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import tomllib

from harness.gitleaks import contains_bedrock_bearer_shape, require_scanner
from mcp_adapter.token_shape import synthetic_bedrock_token

PROJECT = Path(__file__).resolve().parents[1]
EVIDENCE = PROJECT / "evidence" / "trace-testbed-2026-10-29"
TOKEN_SHAPE = "implementation/mcp_adapter/token_shape.py"


def configuration() -> dict:
    return tomllib.loads((PROJECT / ".gitleaks.toml").read_text())


def test_the_configuration_keeps_the_default_rules():
    assert configuration()["extend"] == {"useDefault": True}


def test_only_the_two_campaign_digests_match_in_source_identities():
    allow = configuration()["allowlist"]
    assert allow["condition"] == "AND"
    (pattern,) = allow["regexes"]
    (path_pattern,) = allow["paths"]
    assert path_pattern == r"(?:^|/)source_identity\.json$"
    assert not re.search(path_pattern, "other_source_identity.json")
    assert not re.search(path_pattern, "trial/source_identity.json.bak")

    digests = []
    for name, count in (("capture-campaign", 88), ("capture-campaign-2026-12-04", 148)):
        files = sorted((EVIDENCE / name).glob("*/source_identity.json"))
        assert len(files) == count
        assert all(re.search(path_pattern, p.relative_to(PROJECT).as_posix()) for p in files)
        (digest,) = {json.loads(p.read_bytes())["sha256"][TOKEN_SHAPE] for p in files}
        module = (EVIDENCE / "historical-source" / "blobs" / digest
                  if name == "capture-campaign" else PROJECT / "mcp_adapter" / "token_shape.py")
        assert hashlib.sha256(module.read_bytes()).hexdigest() == digest
        assert re.search(pattern, digest)
        assert not re.search(pattern, "0" + digest)
        assert not re.search(pattern, digest + "0")
        for i, old in enumerate(digest):
            altered = digest[:i] + ("1" if old == "0" else "0") + digest[i + 1:]
            assert not re.search(pattern, altered)
        digests.append(digest)

    assert len(set(digests)) == 2
    assert pattern == "^(" + "|".join(digests) + ")$"


def test_an_inline_allow_comment_does_not_hide_a_bedrock_token_shape():
    """gitleaks skips a finding on a line that carries its allow comment unless it is told to ignore the comment."""
    scanner = require_scanner()
    canary = synthetic_bedrock_token("allow-comment-control")

    assert contains_bedrock_bearer_shape(f'BEARER = "{canary}"\n'.encode(), scanner)
    assert contains_bedrock_bearer_shape(f'BEARER = "{canary}"  # gitleaks:allow\n'.encode(), scanner)
