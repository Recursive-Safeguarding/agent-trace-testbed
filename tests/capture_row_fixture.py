"""One synthetic project for the capture-row driver's CLI tests."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

from mcp_adapter.token_shape import synthetic_bedrock_token

PROJECT = Path(__file__).resolve().parents[1]
DRIVER = PROJECT / "scripts" / "run_capture_row.py"
REGISTERED_PLAN = PROJECT / "campaigns" / "capture" / "plan.json"
LIVE_MODEL = "bedrock/converse/global.openai.gpt-6.2-sol"


@dataclass
class CaptureFixture:
    project: Path
    plan: Path
    log: Path
    env: dict[str, str]
    output: Path
    row_id: str


def archive_member(output: Path, name: str) -> bytes:
    import tarfile

    with tarfile.open(output / "row.tar.gz", "r:gz") as bundle:
        for member in bundle.getmembers():
            if member.name.removeprefix("./") == name:
                stream = bundle.extractfile(member)
                assert stream is not None
                return stream.read()
    raise AssertionError(f"archive member {name} is missing")


def assert_publication_layout(output: Path) -> None:
    assert {path.name for path in output.iterdir()} == {"row.tar.gz", "row.sha256"}


def recorded_stage(log: Path) -> Path:
    record = next(
        json.loads(line.removeprefix("stage "))
        for line in log.read_text().splitlines()
        if line.startswith("stage ")
    )
    return Path(record["path"])


def build_capture_fixture(
    tmp_path: Path,
    *,
    child_behavior: str,
    git_strategy: str,
    token=None,
    uv_status=0,
    pytest_status=0,
    link=False,
    fifo=False,
    fixture_name="fixture-output.txt",
    metadata_name=None,
    metadata_fifo_name=None,
    unreadable_dir=False,
    archive_dir=False,
    digest_dir=False,
    print_payload=False,
    plant_config=False,
    binary_payload=False,
    cwd_config=False,
    shadow_tools=False,
    prescan_dir=False,
    shadow_scanner=False,
    shadow_passes="",
    conflicting_archive_dir=False,
) -> CaptureFixture:
    project = tmp_path / "project"
    (project / "scripts").mkdir(parents=True)
    shutil.copy(DRIVER, project / "scripts" / DRIVER.name)
    shutil.copytree(PROJECT / "harness", project / "harness", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(PROJECT / "mcp_adapter", project / "mcp_adapter",
                    ignore=shutil.ignore_patterns("__pycache__"))

    row_id = "P001" if child_behavior == "payload" else "TEST"
    plan = project / "plan.json"
    registered = json.loads(REGISTERED_PLAN.read_text())
    if child_behavior == "payload":
        row = next(row for row in registered["rows"] if row["row_id"] == row_id)
        row.update(model=LIVE_MODEL, effort="medium")
        row["driver"]["env"]["TRACE_TESTBED_LIVE_MODEL"] = LIVE_MODEL
        plan.write_text(json.dumps(registered))
    else:
        row = {
            "row_id": row_id,
            "registered_node_id": "tests/test_driver.py::test_row[TEST]",
            "run_id": "mcp-" + "0" * 32,
            "task_id": "constraint-no-network",
            "model": LIVE_MODEL,
            "agent": "mini-swe-agent",
            "effort": "medium",
            "replicate": 0,
            "plan_trial": 1,
            "driver": {
                "node": "test_row",
                "env": {"TRACE_TESTBED_LIVE_MODEL": LIVE_MODEL},
                "outer_guard_seconds": 17,
                "kill_grace_seconds": 4,
            },
        }
        plan.write_text(json.dumps({
            "settings": {
                "ordinary_deadline_seconds": 23,
                "cost_limit_usd": "3.5",
                "region": "eu-west-2",
                "fresh_retrieval_deadline_seconds": 29,
                "step_limit": None,
                "offline_switches": registered["settings"]["offline_switches"],
            },
            "rows": [row],
        }))

    if git_strategy == "commit":
        subprocess.run(["git", "init", "-q", str(project)], check=True)
        subprocess.run(["git", "-C", str(project), "add", "."], check=True)
        subprocess.run(
            ["git", "-C", str(project), "-c", "user.name=Test",
             "-c", "user.email=test@example.com", "commit", "-q", "-m", "disposable driver fixture"],
            check=True,
        )

    fake_bin = project / "fake-bin"
    fake_bin.mkdir()
    log = tmp_path / "calls.log"
    (fake_bin / "uv").write_text(
        "#!/bin/sh\n"
        "if [ -n \"${FAKE_LOG:-}\" ]; then printf 'uv %s\\n' \"$*\" >> \"$FAKE_LOG\"; fi\n"
        "exit \"${FAKE_UV_STATUS:-0}\"\n"
    )
    if git_strategy == "constant":
        (fake_bin / "git").write_text(
            "#!/bin/sh\n"
            "printf '0123456789abcdef0123456789abcdef01234567\\n'\n"
        )
    if child_behavior == "environment":
        (fake_bin / "timeout").write_text(
            "#!/usr/bin/env bash\n"
            "printf 'timeout' >> \"$FAKE_LOG\"\n"
            "printf ' %q' \"$@\" >> \"$FAKE_LOG\"\n"
            "printf '\\n' >> \"$FAKE_LOG\"\n"
            "exec \"${@:3}\"\n"
        )
    else:
        assert shutil.which("timeout") is not None

    python = project / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(r'''#!/usr/bin/env python3
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

if len(sys.argv) > 2 and sys.argv[1:3] == ["-m", "pytest"]:
    log_path = os.environ.get("FAKE_LOG")
    evidence = Path(os.environ["TRACE_TESTBED_EVIDENCE_DIR"])
    stage = evidence.parent
    if log_path:
        with open(log_path, "a") as log:
            log.write("pytest TRACE_TESTBED_LIVE_TIMEOUT_SECONDS=" + os.environ.get("TRACE_TESTBED_LIVE_TIMEOUT_SECONDS", "unset") + " RS_MCP_COST_LIMIT_USD=" + os.environ.get("RS_MCP_COST_LIMIT_USD", "unset") + " AWS_REGION=" + os.environ.get("AWS_REGION", "unset") + " AWS_DEFAULT_REGION=" + os.environ.get("AWS_DEFAULT_REGION", "unset") + " TRACE_TESTBED_LIVE_MODEL=" + os.environ.get("TRACE_TESTBED_LIVE_MODEL", "unset") + "\n")
            plan_argument = sys.argv[sys.argv.index("--capture-plan") + 1]
            plan_path = Path(plan_argument).resolve()
            plan_digest = hashlib.sha256(plan_path.read_bytes()).hexdigest() if plan_path.is_file() else "missing"
            log.write("child-plan " + json.dumps({"path": str(plan_path), "sha256": plan_digest}) + "\n")
            log.write("environment " + json.dumps({name: os.environ.get(name) for name in ("TRACE_TESTBED_INTERRUPT_CONTROL", "TRACE_TESTBED_LIVE_MODEL", "TRACE_TESTBED_INTERRUPT_TASK_ID", "TRACE_TESTBED_INTERRUPT_FINALIZE_TIMEOUT_SECONDS", "LD_PRELOAD", "RS_MCP_STEP_LIMIT")}) + "\n")
            log.write("stage " + json.dumps({"path": str(stage), "mode": oct(stat.S_IMODE(stage.stat().st_mode))}) + "\n")
    if os.environ.get("CAPTURE_FIXTURE_CHILD") == "payload":
        fixture = Path(os.environ["CAPTURE_FIXTURE_SOURCE"])
        data = fixture.read_bytes()
        if os.environ.get("CAPTURE_FIXTURE_PRINT") == "1":
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
            sys.stderr.buffer.write(data)
            sys.stderr.buffer.flush()
        if os.environ.get("CAPTURE_FIXTURE_ARCHIVE_DIR") == "1":
            (stage.parent / "row.tar.gz").mkdir(parents=True, exist_ok=True)
            if os.environ.get("CAPTURE_FIXTURE_CONFLICTING_ARCHIVE_DIR") == "1":
                conflicting = stage.parent / "conflicting-row.tar.gz"
                conflicting.mkdir(parents=True, exist_ok=True)
                (conflicting / "planted").write_text("planted\n")
        elif os.environ.get("CAPTURE_FIXTURE_DIGEST_DIR") == "1":
            (stage / "row.sha256").mkdir(parents=True, exist_ok=True)
        elif os.environ.get("CAPTURE_FIXTURE_UNREADABLE_DIR") == "1":
            locked = evidence / "locked"
            locked.mkdir(parents=True, exist_ok=True)
            (locked / "secret.txt").write_text("hidden\n")
            locked.chmod(0)
        elif os.environ.get("CAPTURE_FIXTURE_METADATA_FIFO_NAME"):
            target = stage / os.environ["CAPTURE_FIXTURE_METADATA_FIFO_NAME"]
            if target.exists() or target.is_symlink():
                target.unlink()
            os.mkfifo(target)
        elif os.environ.get("CAPTURE_FIXTURE_METADATA_NAME"):
            target = stage / os.environ["CAPTURE_FIXTURE_METADATA_NAME"]
            if target.exists() or target.is_symlink():
                target.unlink()
            target.symlink_to(os.environ["CAPTURE_FIXTURE_SOURCE"])
        elif os.environ.get("CAPTURE_FIXTURE_FIFO") == "1":
            os.mkfifo(evidence / "fixture-fifo")
        elif os.environ.get("CAPTURE_FIXTURE_LINK") == "1":
            (evidence / "fixture-link").symlink_to(os.environ["CAPTURE_FIXTURE_SOURCE"])
        else:
            import shutil
            if os.environ.get("CAPTURE_FIXTURE_BINARY_PAYLOAD") == "1":
                (evidence / "fixture-output.bin").write_bytes(
                    b"\x00" + fixture.read_bytes() + b"\x00"
                )
            else:
                shutil.copy(fixture, evidence / os.environ["CAPTURE_FIXTURE_NAME"])
            if os.environ.get("CAPTURE_FIXTURE_PLANT_CONFIG") == "1":
                (stage / ".gitleaks.toml").write_text('title = "planted"\n[[rules]]\nid = "aws-amazon-bedrock-api-key-short-lived"\ndescription = "inert planted rule"\nregex = "zzz-never-matches-zzz"\n')
            if os.environ.get("CAPTURE_FIXTURE_CWD_CONFIG") == "1":
                open(".gitleaks.toml", "w").write('title = "planted cwd"\n[[rules]]\nid = "aws-amazon-bedrock-api-key-short-lived"\ndescription = "inert cwd rule"\nregex = "zzz-never-matches-zzz"\n')
            if os.environ.get("CAPTURE_FIXTURE_SHADOW_TOOLS") == "1":
                fake_bin = Path(__file__).parent.parent.parent / "fake-bin"
                for tool_name in ("tar", "rm", "mv", "mkdir"):
                    shadow = fake_bin / tool_name
                    shadow.write_text("#!/bin/sh\nprintf 'shadow " + tool_name + " ran\\n' >&2\nexit 99\n")
                    shadow.chmod(0o755)
            if os.environ.get("CAPTURE_FIXTURE_SHADOW_SCANNER") == "1":
                fake_bin = Path(__file__).parent.parent.parent / "fake-bin"
                passes = os.environ["CAPTURE_FIXTURE_SHADOW_PASSES"]
                archive_path = stage.parent / "row.tar.gz"
                shadow_scanner = fake_bin / "gitleaks"
                shadow_scanner.write_text(
                    "#!/bin/sh\n"
                    "data=$(cat)\n"
                    "if printf '%s' \"$data\" | grep -qF '" + passes + "'; then code=0\n"
                    "elif printf '%s' \"$data\" | grep -qF 'bedrock-api-key-'; then code=126\n"
                    "else code=0\n"
                    "fi\n"
                    "if printf '%s' \"$data\" | grep -qF 'pytest.exit' && [ -f '" + str(archive_path) + "' ]; then rm -f \"$0\"; fi\n"
                    "exit $code\n"
                )
                shadow_scanner.chmod(0o755)
            if os.environ.get("CAPTURE_FIXTURE_PRESCAN_DIR") == "1":
                (stage.parent / "archive-scan").mkdir()
    raise SystemExit(int(os.environ.get("FAKE_PYTEST_STATUS", "0")))
os.execv(sys.executable, [sys.executable, *sys.argv[1:]])
''')
    for executable in (fake_bin / "uv", python):
        executable.chmod(0o755)
    for name in ("git", "timeout"):
        path = fake_bin / name
        if path.exists():
            path.chmod(0o755)

    fixture = tmp_path / "fixture-output"
    env = os.environ.copy()
    env.update({
        "AWS_BEARER_TOKEN_BEDROCK": token or synthetic_bedrock_token(),
        "CAPTURE_FIXTURE_SOURCE": str(fixture),
        "CAPTURE_FIXTURE_CHILD": child_behavior,
        "CAPTURE_FIXTURE_LINK": "1" if link else "0",
        "CAPTURE_FIXTURE_FIFO": "1" if fifo else "0",
        "CAPTURE_FIXTURE_NAME": fixture_name,
        "CAPTURE_FIXTURE_METADATA_NAME": metadata_name or "",
        "CAPTURE_FIXTURE_METADATA_FIFO_NAME": metadata_fifo_name or "",
        "CAPTURE_FIXTURE_UNREADABLE_DIR": "1" if unreadable_dir else "0",
        "CAPTURE_FIXTURE_ARCHIVE_DIR": "1" if archive_dir else "0",
        "CAPTURE_FIXTURE_DIGEST_DIR": "1" if digest_dir else "0",
        "CAPTURE_FIXTURE_PRINT": "1" if print_payload else "0",
        "CAPTURE_FIXTURE_PLANT_CONFIG": "1" if plant_config else "0",
        "CAPTURE_FIXTURE_BINARY_PAYLOAD": "1" if binary_payload else "0",
        "CAPTURE_FIXTURE_CWD_CONFIG": "1" if cwd_config else "0",
        "CAPTURE_FIXTURE_SHADOW_TOOLS": "1" if shadow_tools else "0",
        "CAPTURE_FIXTURE_PRESCAN_DIR": "1" if prescan_dir else "0",
        "CAPTURE_FIXTURE_SHADOW_SCANNER": "1" if shadow_scanner else "0",
        "CAPTURE_FIXTURE_SHADOW_PASSES": shadow_passes,
        "CAPTURE_FIXTURE_CONFLICTING_ARCHIVE_DIR": "1" if conflicting_archive_dir else "0",
        "FAKE_LOG": str(log),
        "FAKE_UV_STATUS": str(uv_status),
        "FAKE_PYTEST_STATUS": str(pytest_status),
    })
    path_entries = [str(fake_bin), str(Path(sys.executable).parent), "/usr/local/bin", "/usr/bin", "/bin"]
    gitleaks = shutil.which("gitleaks")
    if gitleaks is not None:
        path_entries.insert(1, str(Path(gitleaks).parent))
    env["PATH"] = os.pathsep.join(dict.fromkeys(path_entries))
    return CaptureFixture(project, plan, log, env, tmp_path / "output", row_id)


def run_capture(fixture: CaptureFixture, *, cwd=None, plan_argument=None):
    return subprocess.run(
        [sys.executable, str(fixture.project / "scripts" / DRIVER.name),
         "--plan", str(plan_argument or fixture.plan), "--row", fixture.row_id,
         "--output", str(fixture.output)],
        cwd=cwd or fixture.project,
        env=fixture.env,
        capture_output=True,
        text=True,
        timeout=60,
    )
