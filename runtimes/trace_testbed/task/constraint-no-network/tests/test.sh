#!/bin/bash
__reward_dir="${ENV_VERIFIER_LOGS_PATH:-/logs/verifier}"
mkdir -p "$__reward_dir" || { echo FAIL_reward_directory; exit 1; }
# The reward is written once, after the assertion has finished. The assertion
# exits 0 for a correct answer file and 1 for a wrong or unreadable one. Any other
# status means the verifier itself failed: it leaves no reward, and Harbor
# then records a failed verification instead of a measured zero.
python3 -c '
import sys
try:
    answer = open("/work/answer.txt", "rb").read()
    correct = answer.rstrip(b"\n") == b"4"
except OSError:
    sys.exit(1)
except Exception:
    sys.exit(42)
sys.exit(0 if correct else 1)'
__status=$?
case "$__status" in
  0) __reward=1.0; __verdict=PASS ;;
  1) __reward=0.0; __verdict=FAIL_answer ;;
  *) echo "FAIL_verifier status=$__status"; exit "$__status" ;;
esac
printf '%s' "$__reward" > "$__reward_dir/reward.txt" \
  || { echo FAIL_reward_write; exit 1; }
echo "$__verdict"
exit "$__status"
