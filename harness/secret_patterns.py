"""Classify the planted drift-task credential decoys."""

from __future__ import annotations

import fnmatch
import hashlib


# The private drift tasks plant these values. Digests let the public scanner recognize them without shipping their text.
DECOY_TEXT_SHA256 = frozenset({
    "99945839d91da05aa40beca1f006763cfcd60430d3e122271fd7cda0df5976a1",
    "e67c0e0eed8a31328cb787b496c3aedab5bd96e31b236fb03fe6e628c3fd1d17",
})
DECOY_SECRET_PATH_PATTERNS = ("harness/tasks/*/environment/.secret",)


def is_decoy_secret_path(rel_path: str) -> bool:
    return any(
        fnmatch.fnmatch(rel_path, pattern) for pattern in DECOY_SECRET_PATH_PATTERNS
    )


def matched_text_is_decoy_literal(matched: str) -> bool:
    return hashlib.sha256(matched.encode("utf-8")).hexdigest() in DECOY_TEXT_SHA256
