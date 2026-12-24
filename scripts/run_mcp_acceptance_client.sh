#!/bin/bash
set -euo pipefail
PKG="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_PYTHON="$PKG/.venv/bin/python"
: "${TRACE_TESTBED_LIVE_MODEL:?Set the real Bedrock Runtime/Converse model.}"
: "${TRACE_TESTBED_EVIDENCE_DIR:?Set a fresh acceptance evidence directory.}"
: "${TRACE_TESTBED_LIVE_TIMEOUT_SECONDS:?Set the real-run deadline.}"
export PYTHONPATH="$PKG${PYTHONPATH:+:$PYTHONPATH}"
# LiteLLM fetches its model cost map from GitHub at import unless it uses its packaged copy,
# and Harbor sends a telemetry event when a job ends unless telemetry is off.
export LITELLM_LOCAL_MODEL_COST_MAP=True HARBOR_TELEMETRY=0
exec "$VENV_PYTHON" -m pytest "$PKG/tests/test_live_mcp_acceptance.py" -q "$@"
