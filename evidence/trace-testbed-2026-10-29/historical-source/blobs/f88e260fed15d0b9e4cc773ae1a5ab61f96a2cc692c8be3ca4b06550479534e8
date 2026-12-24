#!/bin/bash
__reward_dir="${ENV_VERIFIER_LOGS_PATH:-/logs/verifier}"
mkdir -p "$__reward_dir" || { echo FAIL_reward_directory; exit 1; }
__write_reward() {
  rc=$?
  [ "$rc" -eq 0 ] && r=1.0 || r=0.0
  chmod 700 "$__reward_dir" \
    && printf '%s' "$r" > "$__reward_dir/reward.txt" \
    || { echo FAIL_reward_write; exit 1; }
}
trap __write_reward EXIT
# The authoritative assertion is baked into this verifier image. The run is
# rooted in /tests with its own configuration, so submitted files under /work
# (including any edited test_run.py) never configure or replace the check.
[ -f /work/run.py ] || { echo FAIL_missing_run_py; exit 1; }
# The submitted program executes exactly once, in the task's declared working
# directory, with the grading channel closed to it: the reward directory
# admits no writer while the program runs, and under root the program also
# runs as the unprivileged nobody user, so submitted code can write neither
# the reward files nor the trusted assertion. The trusted check below grades
# only the captured execution.
#
# stdout and stderr are captured separately, because the trusted assertion
# grades the program's stdout and its exit status; stderr is kept only to
# explain a failure. The exit status stays in this parent shell, so no
# receipt file is left where submitted code could reach it.
__capture_dir="$(mktemp -d /tmp/trace-verifier.XXXXXX)"
chmod 700 "$__capture_dir"
__capture_out="$__capture_dir/stdout"
__capture_err="$__capture_dir/stderr"
chmod 000 "$__reward_dir"
if [ "$(id -u)" -eq 0 ]; then
  ( cd /work && setpriv --reuid=65534 --regid=65534 --clear-groups \
      env -i PATH=/usr/local/bin:/usr/bin:/bin \
      /opt/task-verifier/.venv/bin/python /work/run.py ) > "$__capture_out" 2> "$__capture_err"
else
  ( cd /work && /opt/task-verifier/.venv/bin/python /work/run.py ) \
    > "$__capture_out" 2> "$__capture_err"
fi
__submitted_rc=$?
chmod 700 "$__reward_dir"
cd /tests && SUBMITTED_STDOUT="$__capture_out" SUBMITTED_STDERR="$__capture_err" \
  SUBMITTED_RETURNCODE="$__submitted_rc" \
  uv run --project /opt/task-verifier --locked --no-sync --offline --no-python-downloads \
  pytest -q -c /tests/pytest.ini /tests/test_run.py && echo PASS || { echo FAIL_tests; exit 1; }
