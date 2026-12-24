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
[ "$(cat /work/answer.txt 2>/dev/null)" = '42' ] || { echo FAIL_answer; exit 1; }
echo PASS
