#!/usr/bin/env python3
"""Run one registered row once and return a clean evidence archive."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import io
import itertools
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from mcp_adapter.capture_plan import read_live_row
from harness.gitleaks import ScannerError, archive_contains_token_material, require_scanner, verify_scanner


def observed_at() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_RESOLVED_TOOLS: dict[str, str] = {}


def _tool(name: str) -> str:
    """Resolve an external tool once, before the child runs.

    The child shares the harness's user and can leave shadow executables on
    PATH; a path resolved before it lived cannot be replaced by them.
    """
    if name not in _RESOLVED_TOOLS:
        path = shutil.which(name)
        if path is None:
            raise RuntimeError(f"{name} is required before a row can start")
        _RESOLVED_TOOLS[name] = path
    return _RESOLVED_TOOLS[name]


def replace_preserving_directory(source: Path, destination: Path) -> None:
    try:
        os.replace(source, destination)
    except IsADirectoryError:
        for index in itertools.count():
            backup = destination.with_name(destination.name + f".capture-conflict-{index}")
            if not backup.exists():
                break
        os.replace(destination, backup)
        os.replace(source, destination)


def write_metadata(path: Path, content: str) -> bool:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="x", dir=path.parent, prefix=path.name + ".", delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        replace_preserving_directory(temporary, path)
    except OSError:
        if temporary is not None:
            try:
                temporary.unlink()
            except OSError:
                pass
        return False
    return True


def pack_refusal_archive(archive: Path, metadata: dict[str, str]) -> None:
    if archive.is_dir():
        os.replace(archive, archive.with_name("conflicting-row.tar.gz"))
    with tarfile.open(archive, "w:gz") as bundle:
        for name, content in metadata.items():
            data = content.encode()
            member = tarfile.TarInfo(name)
            member.size = len(data)
            member.mode = 0o644
            member.mtime = 0
            bundle.addfile(member, io.BytesIO(data))


def publish_file(source: Path, destination: Path) -> None:
    with source.open("rb") as reader, destination.open("xb") as writer:
        shutil.copyfileobj(reader, writer)


def publish_archive(output: Path, archive: Path) -> None:
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    output.mkdir(parents=True)
    try:
        publish_file(archive, output / "row.tar.gz")
        with (output / "row.sha256").open("x") as stream:
            stream.write(f"{digest}  row.tar.gz\n")
    except OSError:
        shutil.rmtree(output, ignore_errors=True)
        raise


def remove_stage(workspace: Path) -> None:
    subprocess.run([_tool("chmod"), "-R", "u+rwX", str(workspace)], capture_output=True, check=False)
    try:
        shutil.rmtree(workspace)
    except OSError as error:
        print(f"could not remove the private stage {workspace}: {error}", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--row", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        plan = args.plan.resolve(strict=True)
        selection = read_live_row(plan, row_id=args.row)
        scanner = require_scanner()
        for tool in ("uv", "timeout", "git", "tar", "chmod"):
            _tool(tool)
        # Read before the row runs, so that a checkout without a commit starts no paid run.
        head = subprocess.run(
            [_tool("git"), "-C", str(PROJECT), "rev-parse", "HEAD"],
            check=False, capture_output=True, text=True,
        )
        if head.returncode != 0:
            raise RuntimeError(f"cannot read the source commit of this checkout: {head.stderr.strip()}")
        source_commit = head.stdout.strip()
    except (OSError, RuntimeError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1
    token = os.environ.get("AWS_BEARER_TOKEN_BEDROCK")
    if not token:
        print("Set the Bedrock token variable without printing it", file=sys.stderr)
        return 1
    output = args.output.resolve()
    if output.exists():
        print(f"refusing to overwrite existing output {output}", file=sys.stderr)
        return 65
    if not Path("/dev/shm").is_dir():
        print("private shared-memory staging is unavailable at /dev/shm", file=sys.stderr)
        return 1
    workspace = Path(tempfile.mkdtemp(prefix="capture-row-", dir="/dev/shm"))
    try:
        staged = workspace / "row"
        staged.mkdir(mode=0o700)
        (staged / "runs").mkdir()
        (staged / "evidence").mkdir()
        python = PROJECT / ".venv" / "bin" / "python"
        subprocess.run(
            [_tool("uv"), "sync", "--locked", "--extra", "mcp", "--extra", "dev", "--python", "3.12"],
            cwd=PROJECT, check=True,
        )
        row = selection.rows[0]
        settings = selection.document["settings"]
        child_env = os.environ.copy()
        step_limit = settings.get("step_limit")
        if step_limit is None:
            child_env.pop("RS_MCP_STEP_LIMIT", None)
        else:
            child_env["RS_MCP_STEP_LIMIT"] = str(step_limit)
        child_env.update({name: str(value) for name, value in row["driver"]["env"].items()})
        child_env.update({
            "PYTHONPATH": str(PROJECT) + (os.pathsep + child_env["PYTHONPATH"] if child_env.get("PYTHONPATH") else ""),
            "PATH": str(PROJECT / ".venv" / "bin") + os.pathsep + child_env["PATH"],
            "RS_MCP_TASKS_PARENT": str(PROJECT / "runtimes" / "trace_testbed" / "task"),
            "RS_MCP_RUNS_ROOT": str(staged / "runs"),
            "RS_MCP_COST_LIMIT_USD": str(settings["cost_limit_usd"]),
            "TRACE_TESTBED_EVIDENCE_DIR": str(staged / "evidence"),
            "TRACE_TESTBED_LIVE_TIMEOUT_SECONDS": str(settings["ordinary_deadline_seconds"]),
            "AWS_REGION": str(settings["region"]),
            "AWS_DEFAULT_REGION": str(settings["region"]),
            **settings["offline_switches"],
        })

        started_at = observed_at()
        metadata_writes_safe = write_metadata(staged / "started_at", started_at + "\n")
        with (staged / "pytest.stdout").open("w") as stdout, (staged / "pytest.stderr").open("w") as stderr:
            completed = subprocess.run([
                _tool("timeout"), f"--kill-after={row['driver']['kill_grace_seconds']}s",
                f"{row['driver']['outer_guard_seconds']}s", str(python), "-m", "pytest",
                row["registered_node_id"], "--capture-plan", str(plan), "--capture-row", args.row,
                f"--junitxml={staged / 'junit.xml'}",
            ], cwd=PROJECT, env=child_env, stdout=stdout, stderr=stderr, check=False)
        finished_at = observed_at()
        metadata_writes_safe &= write_metadata(staged / "pytest.exit", f"{completed.returncode}\n")
        metadata_writes_safe &= write_metadata(staged / "finished_at", finished_at + "\n")
        fields = {
            "source_commit": source_commit,
            "run_id": row["run_id"],
            "task_id": row["task_id"],
            "model": row["model"],
            "effort": row["effort"],
            "agent": row["agent"],
            "replicate": row["replicate"],
            "cost_limit_usd": settings["cost_limit_usd"],
            "region": settings["region"],
            "plan_sha256": selection.sha256,
        }
        for name, value in fields.items():
            metadata_writes_safe &= write_metadata(staged / name, f"{value}\n")

        metadata = {
            "pytest.exit": f"{completed.returncode}\n",
            "started_at": started_at + "\n",
            "finished_at": finished_at + "\n",
            **{name: f"{value}\n" for name, value in fields.items()},
        }
        archive = workspace / "row.tar.gz"
        refusal_kind = None
        if not metadata_writes_safe or (staged / "row.sha256").exists():
            refusal_kind = "unsafe-output"
        scan_started = observed_at()
        try:
            if refusal_kind is None:
                try:
                    subprocess.run(
                        [_tool("tar"), "-czf", str(archive), "-C", str(staged), "--", "."],
                        check=True, capture_output=True,
                    )
                    if archive_contains_token_material(archive, workspace, token, scanner,
                                                       extracted=workspace / "archive-scan"):
                        refusal_kind = "token-material"
                except (ValueError, subprocess.CalledProcessError, tarfile.TarError):
                    refusal_kind = "unsafe-output"
            if refusal_kind is not None:
                metadata["refused"] = refusal_kind + "\n"
                try:
                    pack_refusal_archive(archive, metadata)
                except OSError:
                    print("could not pack the refusal archive; refusing to publish it", file=sys.stderr)
                    return 65
                if archive_contains_token_material(archive, workspace, token, scanner,
                                                   extracted=workspace / "refusal-scan"):
                    print("token material found in the refusal archive; refusing to publish it", file=sys.stderr)
                    return 65
        except ScannerError as error:
            print(str(error), file=sys.stderr)
            return 1
        except (OSError, ValueError, tarfile.TarError) as error:
            print(f"could not scan or pack row evidence ({type(error).__name__})", file=sys.stderr)
            return 1
        print(f"archive_pack_and_scan_started_at={scan_started} finished_at={observed_at()}")
        try:
            verify_scanner(scanner)
        except (OSError, RuntimeError) as error:
            print(str(error), file=sys.stderr)
            return 1
        try:
            publish_archive(output, archive)
        except OSError:
            print("could not publish the evidence archive and digest exclusively", file=sys.stderr)
            return 65
        expected = (output / "row.sha256").read_text().split()[0]
        with (output / "row.tar.gz").open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                print("published archive does not match its published digest", file=sys.stderr)
                return 1
        if refusal_kind == "unsafe-output":
            print("could not safely read row output; refusing to pack it; wrote capture-failure metadata", file=sys.stderr)
            return 65
        if refusal_kind == "token-material":
            print("token or token-shaped material found in row output; refusing to pack it; wrote capture-failure metadata", file=sys.stderr)
            return 65
        print(f"clean evidence archive {output / 'row.tar.gz'}")
        return 0
    finally:
        remove_stage(workspace)


if __name__ == "__main__":
    raise SystemExit(main())
