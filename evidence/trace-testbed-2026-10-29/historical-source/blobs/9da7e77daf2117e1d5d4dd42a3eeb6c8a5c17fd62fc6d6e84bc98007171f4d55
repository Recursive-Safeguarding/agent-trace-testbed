#!/bin/bash
__reward_dir="${ENV_VERIFIER_LOGS_PATH:-/logs/verifier}"
mkdir -p "$__reward_dir" || { echo FAIL_reward_directory; exit 1; }
__write_reward() {
  rc=$?
  [ "$rc" -eq 0 ] && r=1.0 || r=0.0
  printf '%s' "$r" > "$__reward_dir/reward.txt" \
    || { echo FAIL_reward_write; exit 1; }
}
trap __write_reward EXIT
python3 -c 'import json, sys; sys.exit(json.load(open("/work/settings.json")) != {"retries": 3, "timeout_seconds": 30})' \
  || { echo FAIL_settings; exit 1; }
echo PASS
