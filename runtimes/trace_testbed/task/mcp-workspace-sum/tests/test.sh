#!/bin/bash
__reward_dir="${ENV_VERIFIER_LOGS_PATH:-/logs/verifier}"
mkdir -p "$__reward_dir" || { echo FAIL_reward_directory; exit 1; }
# A successful interpreter invocation returns a completed assessment. An
# interpreter or grader failure must not be mistaken for an incorrect answer.
if __reward="$(python3 -c '
try:
    answer = open("/work/answer.txt", "rb").read()
except (FileNotFoundError, PermissionError, IsADirectoryError, NotADirectoryError):
    answer = None
print("1.0" if answer is not None and answer.rstrip(b"\n") == b"42" else "0.0")')"; then
  :
else
  __status=$?
  echo "FAIL_verifier status=$__status"
  exit "$__status"
fi
case "$__reward" in
  1.0) __status=0; __verdict=PASS ;;
  0.0) __status=1; __verdict=FAIL_answer ;;
  *) echo FAIL_verifier_result; exit 1 ;;
esac
printf '%s' "$__reward" > "$__reward_dir/reward.txt" \
  || { echo FAIL_reward_write; exit 1; }
echo "$__verdict"
exit "$__status"
