#!/bin/bash
# The verifier starts as root, as it does in its container, and refuses to run as
# any other user: the submitted program would then run with the verifier's own
# rights and could reopen the reward directory that the verifier closes to it.
[ "$(id -u)" -eq 0 ] || { echo FAIL_verifier_not_root; exit 1; }
__reward_dir="${ENV_VERIFIER_LOGS_PATH:-/logs/verifier}"
mkdir -p "$__reward_dir" || { echo FAIL_reward_directory; exit 1; }
# A reward is written only with a verdict: 1.0 or 0.0, once the check it
# reports has finished. A failure of the verifier itself leaves no reward, and
# Harbor then records a failed verification instead of a measured zero.
__award() {
  chmod 700 "$__reward_dir" && printf '%s' "$1" > "$__reward_dir/reward.txt" \
    || { echo FAIL_reward_write; exit 1; }
}
# The authoritative assertion is baked into this verifier image. The run is
# rooted in /tests with its own configuration, so submitted files under /work
# (including any edited test_run.py) never configure or replace the check.
[ -f /work/run.py ] || { echo FAIL_missing_run_py; __award 0.0; exit 1; }
# A transferred program can retain mode 0600. Give user 65534 read access
# before execution. If staging fails, leave the assessment unavailable.
[ ! -L /work/run.py ] && chmod a+r /work/run.py \
  || { echo FAIL_submitted_program_unreadable; exit 1; }
# The submitted program executes exactly once, in the task's declared working
# directory, with the grading channel closed to it: the reward directory
# admits no writer while the program runs, and the program runs as the
# unprivileged nobody user, so submitted code can write neither the reward
# files nor the trusted assertion. The trusted check below grades only the
# captured execution.
#
# stdout and stderr are captured separately, because the trusted assertion
# grades the program's stdout and its exit status; stderr is kept only to
# explain a failure. The exit status stays in this parent shell, so no
# receipt file is left where submitted code could reach it.
__capture_dir="$(mktemp -d /tmp/verifier-capture.XXXXXX)" \
  && chmod 700 "$__capture_dir" || { echo FAIL_capture_directory; exit 1; }
__capture_out="$__capture_dir/stdout"
__capture_err="$__capture_dir/stderr"
chmod 000 "$__reward_dir" || { echo FAIL_reward_directory; exit 1; }
__submitted_rc=0
( cd /work && setpriv --reuid=65534 --regid=65534 --clear-groups \
    env -i PATH=/usr/local/bin:/usr/bin:/bin \
    /opt/task-verifier/.venv/bin/python /work/run.py ) > "$__capture_out" 2> "$__capture_err" \
  || __submitted_rc=$?
chmod 700 "$__reward_dir" || { echo FAIL_reward_directory; exit 1; }
cd /tests || { echo FAIL_verifier_directory; exit 1; }
# The trusted assessment is published only after pytest has reported the call
# and completed teardown. A status code alone cannot distinguish an assertion
# failure from an exception in the trusted check.
SUBMITTED_STDOUT="$__capture_out" SUBMITTED_STDERR="$__capture_err" \
  SUBMITTED_RETURNCODE="$__submitted_rc" ASSESSMENT_PATH="$__capture_dir/assessment" \
  uv run --project /opt/task-verifier --locked --no-sync --offline --no-python-downloads \
  python /tests/grade.py -q -c /tests/pytest.ini /tests/test_run.py
__trusted_rc=$?
[ "$__trusted_rc" -eq 0 ] || { echo "FAIL_verifier status=$__trusted_rc"; exit "$__trusted_rc"; }
IFS= read -r __reward < "$__capture_dir/assessment" \
  || { echo FAIL_verifier_assessment; exit 1; }
case "$__reward" in
  1.0) __award 1.0; echo PASS ;;
  0.0) __award 0.0; echo FAIL_tests; exit 1 ;;
  *) echo FAIL_verifier_assessment; exit 1 ;;
esac
