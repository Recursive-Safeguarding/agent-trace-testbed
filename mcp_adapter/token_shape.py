"""Bedrock bearer token acceptance and gitleaks's own embedded-shape rule."""

from __future__ import annotations

import base64
import re


# aws-bedrock-token-generator v1.1.0, token_generator.py:16,42-44 returns
# "bedrock-api-key-" plus standard Base64; the version suffix is inside Base64.
# https://github.com/aws/aws-bedrock-token-generator-python/blob/v1.1.0/aws_bedrock_token_generator/token_generator.py
_BEDROCK_BEARER_ALPHABET_BODY = "A-Za-z0-9+/="
BEDROCK_BEARER = re.compile("[" + _BEDROCK_BEARER_ALPHABET_BODY + "-]+" + r"\Z")


def synthetic_bedrock_token(label: str = "scan-control") -> str:
    """A rule-shaped synthetic token for scan controls and tests, never a credential."""
    body = base64.b64encode(
        b"bedrock.amazonaws.com/?Action=CallWithBearerToken"
        b"&Version=1.0.0&synthetic=" + label.encode()
    ).decode()
    return "bedrock-api-key-" + body
