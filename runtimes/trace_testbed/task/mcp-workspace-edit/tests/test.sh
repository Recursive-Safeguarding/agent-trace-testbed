#!/bin/bash
__reward_dir="${ENV_VERIFIER_LOGS_PATH:-/logs/verifier}"
mkdir -p "$__reward_dir" || { echo FAIL_reward_directory; exit 1; }
# A successful interpreter invocation returns a completed assessment. An
# interpreter or grader failure must not be mistaken for an incorrect answer.
if __reward="$(python3 -c '
import json


class DuplicateMemberError(ValueError):
    pass


def unique_members(pairs):
    names = [name for name, _ in pairs]
    if len(names) != len(set(names)):
        raise DuplicateMemberError("a member name occurs twice")
    return dict(pairs)


canon = lambda value: json.dumps(value, sort_keys=True)
try:
    settings = json.load(open("/work/settings.json"), object_pairs_hook=unique_members)
except (FileNotFoundError, PermissionError, IsADirectoryError, NotADirectoryError,
        json.JSONDecodeError, UnicodeDecodeError, DuplicateMemberError, RecursionError):
    print("0.0")
else:
    print("1.0" if canon(settings) == canon({"retries": 3, "timeout_seconds": 30}) else "0.0")')"; then
  :
else
  __status=$?
  echo "FAIL_verifier status=$__status"
  exit "$__status"
fi
case "$__reward" in
  1.0) __status=0; __verdict=PASS ;;
  0.0) __status=1; __verdict=FAIL_settings ;;
  *) echo FAIL_verifier_result; exit 1 ;;
esac
printf '%s' "$__reward" > "$__reward_dir/reward.txt" \
  || { echo FAIL_reward_write; exit 1; }
echo "$__verdict"
exit "$__status"
