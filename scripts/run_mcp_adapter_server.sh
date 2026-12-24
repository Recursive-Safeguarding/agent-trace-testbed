#!/bin/bash
set -euo pipefail
PKG="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_PYTHON="$PKG/.venv/bin/python"
: "${RS_MCP_TASKS_PARENT:?Set the explicit upstream Harbor task catalogue.}"
: "${RS_MCP_RUNS_ROOT:?Set the explicit output directory.}"
: "${RS_MCP_COST_LIMIT_USD:?Set the configured per-launch cost limit.}"
if [ ! -x "$VENV_PYTHON" ]; then
  echo "Create .venv from uv.lock: uv sync --locked --extra mcp --extra dev --python 3.12" >&2
  exit 2
fi
export PYTHONPATH="$PKG${PYTHONPATH:+:$PYTHONPATH}"
# LiteLLM fetches its model cost map from GitHub at import unless it uses its packaged copy,
# and Harbor sends a telemetry event when a job ends unless telemetry is off.
export LITELLM_LOCAL_MODEL_COST_MAP=True HARBOR_TELEMETRY=0
exec "$VENV_PYTHON" -m mcp_adapter.server
