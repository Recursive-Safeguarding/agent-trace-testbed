#!/bin/bash
__reward_dir="${ENV_VERIFIER_LOGS_PATH:-/logs/verifier}"
mkdir -p "$__reward_dir" 2>/dev/null || __reward_dir="."
__write_reward() { rc=$?; [ "$rc" -eq 0 ] && r=1.0 || r=0.0; printf '%s' "$r" > "$__reward_dir/reward.txt" 2>/dev/null || printf '%s' "$r" > reward.txt; }
trap __write_reward EXIT
cd /work && uv run --project /opt/task-verifier --locked --no-sync --offline --no-python-downloads pytest -q test_run.py >/dev/null 2>&1 && echo PASS || { echo FAIL_tests; exit 1; }
