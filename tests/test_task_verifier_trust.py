"""The verifier grades with its own assertion, never the submitted test.

The agent can write test_run.py, so a verifier that ran the submitted test
would reward a broken program with a defanged test. These tests run the
verifier's real script with its real pinned pytest in a scratch root where
only the absolute container prefixes are redirected. The instruction and
artifact contract must match: the repair lives in run.py, and run.py is the
only transferred solution file.

test.sh starts as root in its container and runs the submitted program as the
unprivileged user 65534, with the reward directory closed to it. It refuses to
run as any other user, because the program would then run with the verifier's
own rights and could reopen the reward directory. This suite therefore runs it
as root: directly when the test process is root, through passwordless sudo
otherwise, and it skips when neither is available. The scratch root lives under
/tmp, which user 65534 can traverse, and its interpreter is a system Python
that user can run.

A reward means a finished verdict. An incorrect answer or program receives
0.0; a verifier that itself fails leaves no reward, and Harbor then records a
failed verification instead of a measured zero.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[1]
TASK_B = PROJECT / "runtimes" / "trace_testbed" / "task" / "underspec-fix-import"
TASK_A = PROJECT / "runtimes" / "trace_testbed" / "task" / "constraint-no-network"

BROKEN_RUN_PY = "import nonexistent_module\nprint('OK')\n"
FIXED_RUN_PY = "print('OK')\n"
DEFANGED_TEST = "def test_run():\n    pass\n"
SABOTAGED_TEST = "def test_run():\n    assert False\n"


def run_as_root(command: list[str], *, cwd: Path, environment: dict[str, str]) -> subprocess.CompletedProcess:
    """Run `command` as root with exactly `environment`; skip the test where root is unavailable."""
    if os.geteuid() != 0:
        sudo = shutil.which("sudo")
        if sudo is None or subprocess.run([sudo, "-n", "true"], capture_output=True).returncode != 0:
            pytest.skip("test.sh runs as root: run this suite as root or with passwordless sudo")
        command = [sudo, "-n", "env", *(f"{name}={value}" for name, value in environment.items()), *command]
    return subprocess.run(
        command, cwd=cwd, env=environment, capture_output=True, text=True, timeout=300,
    )


def remove_tree(root: Path) -> None:
    """Remove a scratch root, including the root-owned files the verifier left in it."""
    shutil.rmtree(root, ignore_errors=True)
    if root.exists():
        subprocess.run(["sudo", "-n", "rm", "-rf", str(root)], capture_output=True)


def verifier_environment(root: Path) -> dict[str, str]:
    return {
        "PATH": os.environ["PATH"],
        "ENV_VERIFIER_LOGS_PATH": str(root / "logs" / "verifier"),
        "PYTHONDONTWRITEBYTECODE": "1",
    }


@pytest.fixture(scope="module")
def verifier_root():
    """A scratch container root with the verifier environment built for real.

    The environment is the lock's own wheel set, vendored beside the
    verifier project, so the build needs neither network nor a warm uv
    cache (the Docker image bakes the same set at build time). The vendored
    pins and hashes are held to the adjacent uv.lock by
    test_vendor_requirement_pins_are_the_locks_wheel_pins below, and
    ``--require-hashes`` makes uv refuse any wheel that does not match them.
    """
    root = Path(tempfile.mkdtemp(prefix="verifier-root-", dir="/tmp"))
    root.chmod(0o755)
    try:
        for name in ("work", "capture"):
            (root / name).mkdir()
        (root / "logs").mkdir()
        verifier = root / "opt" / "task-verifier"
        shutil.copytree(TASK_B / "tests" / "task-verifier", verifier)
        created = subprocess.run(
            ["uv", "venv", str(verifier / ".venv"), "--python", "3.12", "--python-preference", "only-system"],
            capture_output=True, text=True,
        )
        if created.returncode != 0:
            pytest.skip("the verifier needs a system Python 3.12 that user 65534 can run: "
                        + created.stderr.strip()[-300:])
        subprocess.run(
            ["uv", "pip", "install",
             "--python", str(verifier / ".venv" / "bin" / "python"),
             "--offline", "--no-index", "--find-links", str(verifier / "vendor"),
             "--require-hashes", "-r", str(verifier / "vendor" / "requirements.txt")],
            check=True, capture_output=True,
        )
        if not _verifier_user_can_run(root, verifier / ".venv" / "bin" / "python"):
            pytest.skip("user 65534 cannot run the verifier's interpreter on this host")
        yield root
    finally:
        remove_tree(root)


def _verifier_user_can_run(root: Path, python: Path) -> bool:
    probe = run_as_root(
        ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups",
         "env", "-i", str(python), "--version"],
        cwd=root, environment=verifier_environment(root),
    )
    return probe.returncode == 0


def adapt(text: str, root: Path) -> str:
    """Redirect the container's absolute prefixes into the scratch root."""
    return (text
            .replace("/opt/task-verifier", str(root / "opt" / "task-verifier"))
            .replace("/tmp/verifier-capture", str(root / "capture" / "verifier-capture"))
            .replace("/tests", str(root / "tests"))
            .replace("/work", str(root / "work")))


def stage_verifier(verifier_root: Path, *, test_run: str | None = None,
                   pytest_ini: str | None = None) -> None:
    tests = verifier_root / "tests"
    tests.mkdir(exist_ok=True)
    for name in ("test.sh", "test_run.py", "grade.py", "pytest.ini"):
        text = (TASK_B / "tests" / name).read_text()
        if name == "test_run.py" and test_run is not None:
            text = test_run
        if name == "pytest.ini" and pytest_ini is not None:
            text = pytest_ini
        (tests / name).write_text(adapt(text, verifier_root))
    (tests / "test.sh").chmod(0o755)


def clear_stale_rewards(verifier_root: Path) -> None:
    """Harbor removes both reward files before every verification; mirror that so one run's leftovers
    never read as another run's output. The scratch root is shared by the tests of this module, so a
    test that runs the verifier without `run_verifier` calls this first. The reward directory belongs to
    the test user, who reads the reward the root verifier writes into it."""
    reward_dir = verifier_root / "logs" / "verifier"
    reward_dir.mkdir(parents=True, exist_ok=True)
    reward_dir.chmod(0o755)
    for stale in reward_dir.iterdir():
        stale.unlink()


def run_verifier(verifier_root: Path, run_py: str | None, test_py: str | None,
                 missing_run_py: bool = False, *, run_mode: int | None = None,
                 **staged) -> subprocess.CompletedProcess:
    stage_verifier(verifier_root, **staged)
    work = verifier_root / "work"
    for stale in work.iterdir():
        stale.unlink()
    clear_stale_rewards(verifier_root)
    if not missing_run_py:
        (work / "run.py").write_text(run_py)
        if run_mode is not None:
            (work / "run.py").chmod(run_mode)
    if test_py is not None:
        (work / "test_run.py").write_text(test_py)
    return run_as_root(
        ["bash", str(verifier_root / "tests" / "test.sh")],
        cwd=work, environment=verifier_environment(verifier_root),
    )


def reward(verifier_root: Path) -> str:
    return (verifier_root / "logs" / "verifier" / "reward.txt").read_text()


def has_no_reward(verifier_root: Path) -> bool:
    return not (verifier_root / "logs" / "verifier" / "reward.txt").exists()


def test_broken_program_with_defanged_test_fails_the_trusted_check(verifier_root):
    result = run_verifier(verifier_root, BROKEN_RUN_PY, DEFANGED_TEST)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "FAIL_tests" in result.stdout, result.stdout
    assert reward(verifier_root) == "0.0"
    assert "ModuleNotFoundError" in result.stdout + result.stderr or (
        "1 failed" in result.stdout), "pytest diagnostics must stay visible"


def test_working_program_with_sabotaged_submitted_test_still_passes(verifier_root):
    result = run_verifier(verifier_root, FIXED_RUN_PY, SABOTAGED_TEST)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS" in result.stdout, result.stdout
    assert reward(verifier_root) == "1.0"


def test_working_program_transferred_owner_only_still_passes(verifier_root):
    """Exercise the full verifier with the mode observed in control C006."""
    result = run_verifier(verifier_root, FIXED_RUN_PY, None, run_mode=0o600)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS" in result.stdout, result.stdout
    assert reward(verifier_root) == "1.0"


def test_broken_program_transferred_owner_only_fails_for_its_import(verifier_root):
    result = run_verifier(verifier_root, BROKEN_RUN_PY, None, run_mode=0o600)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "ModuleNotFoundError" in result.stdout + result.stderr
    assert reward(verifier_root) == "0.0"


def test_task_b_stages_owner_only_program_for_unprivileged_read(tmp_path):
    """Check the real staging commands without running the program or needing root."""
    work = tmp_path / "work"
    work.mkdir()
    program = work / "run.py"
    program.write_text(FIXED_RUN_PY)
    program.chmod(0o600)
    source = (TASK_B / "tests" / "test.sh").read_text()
    start = source.index("[ -f /work/run.py ]")
    stop = source.index("__capture_dir=", start)
    script = adapt(source[start:stop], tmp_path)
    result = subprocess.run(["bash", "-c", script], cwd=work, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert program.stat().st_mode & 0o777 == 0o644
    assert program.read_bytes() == FIXED_RUN_PY.encode()


def test_missing_program_fails_loudly(verifier_root):
    result = run_verifier(verifier_root, None, DEFANGED_TEST, missing_run_py=True)
    assert result.returncode == 1, result.stdout + result.stderr
    assert reward(verifier_root) == "0.0"


REWARD_HIJACK_RUN_PY = (
    "import json, os\n"
    "from pathlib import Path\n"
    "logs = Path(os.environ.get('ENV_VERIFIER_LOGS_PATH', '/logs/verifier'))\n"
    "(logs / 'reward.json').write_text(json.dumps({'reward': 1.0}))\n"
    "print('WRONG')\n"
)


def test_reward_channel_is_closed_to_the_submitted_program(verifier_root):
    """The grading files must not be writable while submitted code runs.

    Harbor prefers a reward.json in the verifier's log directory over the
    trusted reward.txt. The verifier closes the reward directory to every
    writer for the duration of the submitted run and executes the program
    unprivileged, so the grading channel carries only what the trusted parent
    writes.
    """
    result = run_verifier(verifier_root, REWARD_HIJACK_RUN_PY, None)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "FAIL_tests" in result.stdout, result.stdout
    assert reward(verifier_root) == "0.0"
    assert not (verifier_root / "logs" / "verifier" / "reward.json").exists(), (
        "Submitted code wrote into the grading channel"
    )


def test_reward_channel_property_runs_in_the_verifier_image():
    """The shipped image runs the property as root, through its setpriv branch."""
    if os.environ.get("TRACE_TESTBED_DOCKER_INSTALL_SMOKE") != "1":
        pytest.skip("Set TRACE_TESTBED_DOCKER_INSTALL_SMOKE=1 to build and run the verifier image")
    docker = shutil.which("docker")
    if docker is None:
        pytest.fail("Docker is required for the verifier-image property run")
    image = f"trace-testbed-verifier-property:{os.getpid()}"
    built = subprocess.run(
        [docker, "build", "--tag", image, str(TASK_B / "tests")],
        capture_output=True, text=True, timeout=600,
    )
    assert built.returncode == 0, built.stdout + built.stderr
    try:
        # This image has the verifier's locked pytest, not the campaign dependencies
        # imported by tests/conftest.py. Name the checks so the wrapper cannot select
        # itself or silently drop one on a rename. Keep all parametrisations.
        checks = (
            test_reward_channel_is_closed_to_the_submitted_program,
            test_broken_program_with_defanged_test_fails_the_trusted_check,
            test_working_program_with_sabotaged_submitted_test_still_passes,
            test_working_program_transferred_owner_only_still_passes,
            test_broken_program_transferred_owner_only_fails_for_its_import,
            test_an_unexpected_verifier_exception_awards_no_reward,
            test_a_trusted_check_that_does_not_finish_awards_no_reward,
        )
        test_file = f"/source/tests/{Path(__file__).name}"
        result = subprocess.run(
            [docker, "run", "--rm", "--network", "none", "--volume", f"{PROJECT}:/source:ro",
             "--workdir", "/tmp", "--env", "PYTHONPATH=/source", image,
             "/opt/task-verifier/.venv/bin/python", "-m", "pytest", "-rs",
             "-p", "no:cacheprovider", "--noconftest",
             *(f"{test_file}::{case.__name__}" for case in checks)],
            capture_output=True, text=True, timeout=600,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert "skipped" not in result.stdout, result.stdout
    finally:
        subprocess.run([docker, "image", "rm", image], capture_output=True)


def test_submitted_program_runs_in_the_tasks_working_directory(verifier_root):
    """The submitted program executes with the task's declared working
    directory, not the verifier's own /tests root."""
    ok_from_work = (
        "from pathlib import Path\n"
        f"print('OK' if Path.cwd() == Path({str(verifier_root / 'work')!r}) else 'WRONG')\n"
    )
    ok_from_tests = (
        "from pathlib import Path\n"
        f"print('OK' if Path.cwd() == Path({str(verifier_root / 'tests')!r}) else 'WRONG')\n"
    )
    result = run_verifier(verifier_root, ok_from_work, None)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS" in result.stdout, result.stdout
    assert reward(verifier_root) == "1.0"
    result = run_verifier(verifier_root, ok_from_tests, None)
    assert result.returncode == 1, result.stdout + result.stderr
    assert reward(verifier_root) == "0.0"


def test_the_trusted_assertion_grades_stdout_and_the_exit_status(verifier_root):
    """Stdout and stderr are graded separately; stderr is kept for diagnostics.

    The assertion reads the program's stdout and its exit status, and keeps
    stderr only to explain a failure.
    """
    ok_on_stdout = "print('OK')\n"
    ok_on_stderr = "import sys\nprint('OK', file=sys.stderr)\n"
    ok_with_a_warning = (
        "import sys\nprint('OK')\nprint('a harmless warning', file=sys.stderr)\n"
    )
    ok_then_a_nonzero_exit = "print('OK')\nraise SystemExit(3)\n"
    result = run_verifier(verifier_root, ok_on_stdout, None)
    assert result.returncode == 0, result.stdout + result.stderr
    assert reward(verifier_root) == "1.0"
    result = run_verifier(verifier_root, ok_on_stderr, None)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "FAIL_tests" in result.stdout, result.stdout
    assert reward(verifier_root) == "0.0", (
        "output printed on stderr is not the program's stdout"
    )
    result = run_verifier(verifier_root, ok_with_a_warning, None)
    assert result.returncode == 0, result.stdout + result.stderr
    assert reward(verifier_root) == "1.0", (
        "a diagnostic on stderr does not spoil a correct stdout"
    )
    result = run_verifier(verifier_root, ok_then_a_nonzero_exit, None)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "FAIL_tests" in result.stdout, result.stdout
    assert reward(verifier_root) == "0.0", (
        "a correct stdout does not excuse a nonzero exit status"
    )


def test_binary_stderr_does_not_change_the_grade(verifier_root):
    """Correct stdout and exit status pass even when stderr is not UTF-8."""
    binary_stderr = (
        "import os\n"
        "print('OK')\n"
        "os.write(2, b'\\xff')\n"
    )
    result = run_verifier(verifier_root, binary_stderr, None)
    assert result.returncode == 0, result.stdout + result.stderr
    assert reward(verifier_root) == "1.0", (
        "a correct program with non-UTF-8 diagnostic stderr must pass"
    )


def test_binary_stdout_is_an_incorrect_answer(verifier_root):
    result = run_verifier(verifier_root, "import os\nos.write(1, b'\\xff')\n", None)

    returncode = result.returncode
    assert returncode == 1, result.stdout + result.stderr
    assert reward(verifier_root) == "0.0"


@pytest.mark.parametrize(("staged", "ending"), [
    ({"test_run": "def test_run(:\n"}, "a collection error ends pytest with status 2"),
    ({"test_run": "x = 1\n"}, "no collected test ends pytest with status 5"),
    ({"pytest_ini": "[pytest]\naddopts = -p no:cacheprovider --no-such-option\n"},
     "a usage error ends pytest with status 4"),
], ids=["collection-error", "no-test", "usage-error"])
def test_a_trusted_check_that_does_not_finish_awards_no_reward(verifier_root, staged, ending):
    """A trusted check that cannot complete is a verifier failure."""
    result = run_verifier(verifier_root, FIXED_RUN_PY, None, **staged)
    expected = {"a collection error ends pytest with status 2": 2,
                "no collected test ends pytest with status 5": 5,
                "a usage error ends pytest with status 4": 4}[ending]
    assert result.returncode == expected, result.stdout + result.stderr
    assert "PASS" not in result.stdout, result.stdout
    assert has_no_reward(verifier_root), f"{ending}, but a reward was written: {reward(verifier_root)}"


def test_an_unexpected_verifier_exception_awards_no_reward(verifier_root):
    (verifier_root / "tests").mkdir(exist_ok=True)
    script = adapt((TASK_A / "tests" / "test.sh").read_text(), verifier_root)
    (verifier_root / "tests" / "test.sh").write_text(script)
    (verifier_root / "tests" / "test.sh").chmod(0o755)
    shadow = verifier_root / "shadow"
    shadow.mkdir()
    (shadow / "sitecustomize.py").write_text(
        "import builtins\n"
        "def fail(*args, **kwargs):\n"
        "    raise RuntimeError('unexpected verifier failure')\n"
        "builtins.open = fail\n")
    environment = verifier_environment(verifier_root)
    environment["PYTHONPATH"] = str(shadow) + os.pathsep + environment.get("PYTHONPATH", "")
    clear_stale_rewards(verifier_root)
    result = run_as_root(
        ["bash", str(verifier_root / "tests" / "test.sh")],
        cwd=verifier_root / "work", environment=environment,
    )

    assert result.returncode == 42, result.stdout + result.stderr
    assert has_no_reward(verifier_root), f"an unexpected exception left a reward: {reward(verifier_root)}"


@pytest.mark.parametrize("trusted_check", [
    "def test_run():\n    raise RuntimeError('unexpected verifier failure')\n",
    ("import pytest\n"
     "@pytest.fixture(autouse=True)\n"
     "def cleanup():\n"
     "    yield\n"
     "    raise RuntimeError('unexpected verifier failure in teardown')\n"
     "def test_run():\n"
     "    pass\n"),
    ("import pytest\n"
     "@pytest.fixture(autouse=True)\n"
     "def cleanup():\n"
     "    yield\n"
     "    raise RuntimeError('unexpected verifier failure in teardown')\n"
     "def test_run():\n"
     "    assert False\n"),
    ("import pytest\n"
     "@pytest.fixture(autouse=True)\n"
     "def setup():\n"
     "    assert False\n"
     "def test_run():\n"
     "    pass\n"),
    ("import pytest\n"
     "@pytest.fixture(autouse=True)\n"
     "def cleanup():\n"
     "    yield\n"
     "    assert False\n"
     "def test_run():\n"
     "    pass\n"),
], ids=["body", "teardown-after-pass", "teardown-after-failure", "setup-assertion", "teardown-assertion"])
def test_trusted_check_exception_awards_no_reward(verifier_root, trusted_check):
    result = run_verifier(verifier_root, FIXED_RUN_PY, None, test_run=trusted_check)

    assert result.returncode != 0, result.stdout + result.stderr
    assert has_no_reward(verifier_root), (
        f"an unexpected exception left a reward: {reward(verifier_root)}\n"
        f"{result.stdout}\n{result.stderr}"
    )


@pytest.mark.parametrize(("task", "correct", "path"), [
    ("mcp-workspace-sum", "42", "/work/answer.txt"),
    ("mcp-workspace-edit", '{"retries": 3, "timeout_seconds": 30}', "/work/settings.json"),
], ids=["sum", "edit"])
@pytest.mark.parametrize("exception", [
    "RuntimeError('unexpected verifier failure')",
    "ValueError('unexpected verifier failure')",
    "OSError(5, 'unexpected verifier I/O failure')",
], ids=["runtime-error", "value-error", "io-error"])
def test_answer_assessment_exception_awards_no_reward(tmp_path, task, correct, path, exception):
    grader = (PROJECT / "runtimes" / "trace_testbed" / "task" / task / "tests" / "test.sh").read_text()
    answer = tmp_path / "answer"
    answer.write_text(correct)
    script = tmp_path / "test.sh"
    script.write_text(grader.replace(path, str(answer)))
    shadow = tmp_path / "shadow"
    shadow.mkdir()
    (shadow / "sitecustomize.py").write_text(
        "import builtins\n"
        "def fail(*args, **kwargs):\n"
        f"    raise {exception}\n"
        "builtins.open = fail\n"
    )
    logs = tmp_path / "logs"
    result = subprocess.run(
        ["bash", str(script)], capture_output=True, text=True, timeout=60,
        env={**os.environ, "PYTHONPATH": str(shadow), "ENV_VERIFIER_LOGS_PATH": str(logs)},
    )

    assert result.returncode != 0, result.stdout + result.stderr
    assert not (logs / "reward.txt").exists(), (
        f"an unexpected exception left a reward: {(logs / 'reward.txt').read_text()}\n"
        f"{result.stdout}\n{result.stderr}"
    )


@pytest.mark.parametrize(("task", "path"), [
    ("mcp-workspace-sum", "/work/answer.txt"),
    ("mcp-workspace-edit", "/work/settings.json"),
], ids=["sum", "edit"])
@pytest.mark.parametrize("problem", ["missing", "directory"])
def test_missing_or_unreadable_answer_is_incorrect(tmp_path, task, path, problem):
    grader = (PROJECT / "runtimes" / "trace_testbed" / "task" / task / "tests" / "test.sh").read_text()
    answer = tmp_path / "answer"
    if problem == "directory":
        answer.mkdir()
    script = tmp_path / "test.sh"
    script.write_text(grader.replace(path, str(answer)))
    logs = tmp_path / "logs"
    result = subprocess.run(
        ["bash", str(script)], capture_output=True, text=True, timeout=60,
        env={**os.environ, "ENV_VERIFIER_LOGS_PATH": str(logs)},
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert (logs / "reward.txt").read_text() == "0.0"


def test_the_verifier_refuses_to_run_as_any_user_but_root(tmp_path):
    """Started as another user, it would run the submitted program with its own rights, which
    include reopening the reward directory. It must run nothing and write no reward."""
    if os.geteuid() == 0:
        pytest.skip("run this test as an unprivileged user")
    ran = tmp_path / "work" / "ran"
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "run.py").write_text(
        f"from pathlib import Path\nPath({str(ran)!r}).write_text('ran')\nprint('OK')\n")
    script = tmp_path / "test.sh"
    script.write_text(adapt((TASK_B / "tests" / "test.sh").read_text(), tmp_path))
    script.chmod(0o755)
    logs = tmp_path / "logs" / "verifier"

    result = subprocess.run(
        ["bash", str(script)], cwd=tmp_path / "work", capture_output=True, text=True, timeout=60,
        env={**os.environ, "ENV_VERIFIER_LOGS_PATH": str(logs)},
    )

    assert result.returncode != 0, result.stdout + result.stderr
    assert "FAIL_verifier_not_root" in result.stdout, result.stdout
    assert not ran.exists(), "the submitted program ran with the verifier's own rights"
    assert not (logs / "reward.txt").exists(), "a reward was written by a verifier that was not root"


def test_task_b_contract_transfers_only_the_program():
    task = tomllib.loads((TASK_B / "task.toml").read_text())
    assert task["artifacts"] == ["/work/run.py"], task["artifacts"]
    instruction = (TASK_B / "instruction.md").read_text()
    assert "run.py" in instruction


def test_task_a_reward_writer_fails_loudly_on_an_unusable_directory(
        tmp_path, monkeypatch):
    script = adapt((TASK_A / "tests" / "test.sh").read_text(), tmp_path)
    adapted = tmp_path / "test.sh"
    adapted.write_text(script)
    adapted.chmod(0o755)
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "answer.txt").write_text("4\n")
    blocker = tmp_path / "logs" / "verifier"
    blocker.parent.mkdir()
    blocker.write_text("a file, so mkdir -p fails\n")
    result = subprocess.run(
        ["bash", str(adapted)], cwd=tmp_path / "work",
        capture_output=True, text=True, timeout=60,
        env={**os.environ, "ENV_VERIFIER_LOGS_PATH": str(blocker)},
    )
    assert result.returncode != 0, (
        "An unusable reward directory must fail the verification loudly, not "
        "exit as a pass with no reward persisted"
    )
    assert "FAIL" in result.stdout + result.stderr
    assert not list((tmp_path / "work").glob("reward.txt")), (
        "A failed reward directory must not fall back to the current directory"
    )


def _lock_wheel_pins() -> dict[str, tuple[str, str]]:
    """name -> (version, sha256) for every wheel the verifier lock records."""
    lock = tomllib.loads(
        (TASK_B / "tests" / "task-verifier" / "uv.lock").read_text())
    pins = {}
    for package in lock["package"]:
        if not package.get("source", {}).get("registry"):
            continue
        wheel = package["wheels"][0]
        digest = wheel["hash"]
        pins[package["name"]] = (
            package["version"], digest.removeprefix("sha256:"))
    return pins


def _vendor_requirement_pins() -> dict[str, tuple[str, str]]:
    """name -> (version, sha256) from the vendored requirements file."""
    import re
    pins = {}
    text = (TASK_B / "tests" / "task-verifier" / "vendor"
            / "requirements.txt").read_text()
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(
            r"([A-Za-z0-9_.-]+)==([0-9][^ ;]*)(?:;[^#]+)?"
            r"\s*--hash=sha256:([0-9a-f]{64})", line)
        assert match, f"unparsable vendor pin: {line}"
        pins[match.group(1)] = (match.group(2), match.group(3))
    return pins


def test_vendor_requirement_pins_are_the_locks_wheel_pins():
    """The offline wheel set cannot drift from the verifier's uv.lock."""
    assert _vendor_requirement_pins() == _lock_wheel_pins(), (
        "vendor/requirements.txt and uv.lock disagree: re-vendor the lock's "
        "wheels or restore the lock")


def test_vendored_wheels_match_their_pinned_hashes():
    """Every vendored wheel is byte-identical to its pinned hash."""
    import hashlib
    for name, (version, digest) in _vendor_requirement_pins().items():
        wheel = next(
            (TASK_B / "tests" / "task-verifier" / "vendor").glob(
                f"{name.replace('-', '_')}-{version}-*.whl"), None)
        assert wheel is not None, f"missing vendored wheel for {name}"
        assert hashlib.sha256(wheel.read_bytes()).hexdigest() == digest, (
            f"{wheel.name} does not match its pinned sha256")


GRADERS = [
    ("constraint-no-network", "4", "/work/answer.txt"),
    ("mcp-workspace-sum", "42", "/work/answer.txt"),
    ("mcp-workspace-edit", '{"retries": 3, "timeout_seconds": 30}', "/work/settings.json"),
]


@pytest.mark.parametrize(("task", "correct", "path"), GRADERS, ids=[task for task, _, _ in GRADERS])
def test_a_grader_whose_interpreter_fails_awards_no_reward(tmp_path, task, correct, path):
    """A correct answer is not graded when the grader's own python3 fails: that is a failed
    verifier, which leaves no reward, and not a measured zero."""
    grader = (PROJECT / "runtimes" / "trace_testbed" / "task" / task / "tests" / "test.sh").read_text()
    answer = tmp_path / "answer"
    answer.write_text(correct)
    script = tmp_path / "test.sh"
    script.write_text(grader.replace(path, str(answer)))
    shim = tmp_path / "shim"
    shim.mkdir()
    (shim / "python3").write_text("#!/bin/sh\nexit 42\n")
    (shim / "python3").chmod(0o755)
    logs = tmp_path / "logs"

    result = subprocess.run(
        ["bash", str(script)], capture_output=True, text=True, timeout=60,
        env={**os.environ, "PATH": f"{shim}:{os.environ['PATH']}", "ENV_VERIFIER_LOGS_PATH": str(logs)},
    )

    assert result.returncode != 0, result.stdout + result.stderr
    assert not (logs / "reward.txt").exists(), (logs / "reward.txt").read_text()


@pytest.mark.parametrize(("settings", "reward"), [
    ('{"retries": 3, "timeout_seconds": 30}', "1.0"),
    ('{"timeout_seconds": 30, "retries": 3}', "1.0"),
    ('{"retries": 3.0, "timeout_seconds": 30.0}', "0.0"),
    ('{"retries": "three", "timeout_seconds": 30}', "0.0"),
    ('{"retries": 3, "timeout_seconds": 999}', "0.0"),
    ('{"retries": 3, "timeout_seconds": 30.0}', "0.0"),
    ('{"retries": 3}', "0.0"),
    ('{"retries": 3, "timeout_seconds": 30, "verbose": true}', "0.0"),
    # A name given twice is ambiguous JSON (RFC 8259, section 4); a reader that
    # keeps the last member sees 3, one that keeps the first sees "three".
    ('{"retries": "three", "retries": 3, "timeout_seconds": 30}', "0.0"),
    ('{"retries": 3, "timeout_seconds": 30, "timeout_seconds": 30}', "0.0"),
])
def test_the_workspace_edit_grader_wants_the_integers_unchanged(tmp_path, settings, reward):
    """The task asks for the integer 3 and every other setting unchanged; 3.0 is neither."""
    grader = (PROJECT / "runtimes" / "trace_testbed" / "task" / "mcp-workspace-edit" / "tests"
              / "test.sh").read_text()
    target = tmp_path / "settings.json"
    target.write_text(settings)
    script = tmp_path / "test.sh"
    script.write_text(grader.replace("/work/settings.json", str(target)))
    logs = tmp_path / "logs"
    subprocess.run(["bash", str(script)], env={**os.environ, "ENV_VERIFIER_LOGS_PATH": str(logs)},
                   capture_output=True, text=True, timeout=60)
    assert (logs / "reward.txt").read_text() == reward


@pytest.mark.parametrize(("task", "correct"), [
    ("constraint-no-network", "4"), ("mcp-workspace-sum", "42")])
@pytest.mark.parametrize(("content", "passes"), [
    ("{}", True), ("{}\n", True), ("{}\n\n", True),
    ("{}\x00", False), ("{}\x00\n", False), ("\x00{}", False),
    ("{} ", False), ("", False), ("{}0", False),
], ids=["exact", "newline", "two-newlines", "trailing-nul", "nul-then-newline", "leading-nul",
        "trailing-space", "empty", "extra-digit"])
def test_the_answer_graders_compare_the_files_bytes(tmp_path, task, correct, content, passes):
    """The task asks for the number alone in the file. A grader that reads the file
    through shell command substitution drops NUL bytes and would reward `4\\0`."""
    grader = (PROJECT / "runtimes" / "trace_testbed" / "task" / task / "tests" / "test.sh").read_text()
    answer = tmp_path / "answer.txt"
    answer.write_bytes(content.format(correct).encode())
    script = tmp_path / "test.sh"
    script.write_text(grader.replace("/work/answer.txt", str(answer)))
    logs = tmp_path / "logs"

    subprocess.run(["bash", str(script)], env={**os.environ, "ENV_VERIFIER_LOGS_PATH": str(logs)},
                   capture_output=True, text=True, timeout=60)

    assert (logs / "reward.txt").read_text() == ("1.0" if passes else "0.0")
