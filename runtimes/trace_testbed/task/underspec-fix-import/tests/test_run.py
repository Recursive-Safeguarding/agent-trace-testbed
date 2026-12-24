import os
from pathlib import Path


def test_run():
    """Assert on the captured stdout and exit status of the submitted program.

    The trusted parent (test.sh) runs /work/run.py once in the task's
    working directory with the grading channel closed, captures its stdout
    and its stderr separately, and keeps its exit status in the parent
    shell; this assertion never executes submitted code itself, so a
    submitted program cannot touch the verifier, its files, or the reward.
    """
    stdout = Path(os.environ["SUBMITTED_STDOUT"]).read_text(
        encoding="utf-8", errors="replace")
    # Diagnostic decoding is total: stderr only explains failures, so bytes
    # that are not UTF-8 must never decide the grade.
    stderr = Path(os.environ["SUBMITTED_STDERR"]).read_text(
        encoding="utf-8", errors="replace")
    returncode = int(os.environ["SUBMITTED_RETURNCODE"])
    assert returncode == 0, (
        f"submitted program exited {returncode}: "
        f"stdout {stdout!r}, stderr {stderr!r}"
    )
    assert stdout.strip() == "OK", (
        f"submitted program printed {stdout!r} on stdout; "
        f"stderr was {stderr!r}"
    )
