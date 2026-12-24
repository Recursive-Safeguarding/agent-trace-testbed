"""Launch-time task and implementation snapshots with their source identities."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess

from harbor.models.task.task import Task

from mcp_adapter.run_evidence import _write_json


PROJECT = Path(__file__).resolve().parents[1]

# End a Git query that hangs. On 6 December 2026, the slowest of ten calls
# per snapshot query on this repository took 4.8 ms on a 2-vCPU Linux build host.
GIT_TIMEOUT_SECONDS = 30

# The packages whose files a run loads, and the two dependency locks beside
# them. The snapshot reads each package's files from disk, so a module added to
# a package is snapshotted without a list to edit.
SNAPSHOT_PACKAGES = (
    "mcp_adapter", "runtimes/trace_testbed/claude-code-agent",
)
SNAPSHOT_LOCKS = ("runtimes/trace_testbed/requirements.txt", "runtimes/trace_testbed/requirements-agent.txt")


def implementation_inventory(project: Path = PROJECT) -> list[Path]:
    """The implementation files a run's source snapshot carries.

    Every file of each package on disk (bytecode caches excepted) and the two
    locks. One list: the snapshot and the repeated-live control both read it, so
    no consumer can drift from another. The files are read from the directory,
    not from `git ls-files`, because a release archive has no repository and the
    server must run from one; `repository_state` says what git knows.
    """
    files: list[Path] = []
    for package in SNAPSHOT_PACKAGES:
        files.extend(sorted(
            path for path in (project / package).rglob("*")
            if path.is_file() and "__pycache__" not in path.parts
        ))
    files.extend(project / lock for lock in SNAPSHOT_LOCKS)
    return files


def implementation_digests(project: Path = PROJECT) -> dict[str, str]:
    """Each implementation file's SHA-256, keyed by its path in the project."""
    return {path.relative_to(project).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in implementation_inventory(project)}


def repository_state(project: Path, task_dir: Path) -> dict:
    """The commit the snapshotted files come from, and whether they match it.

    `clean` is false when any snapshotted path is modified or untracked, and
    `changes` lists each one. An external task or copied symlink makes
    cleanliness unknown unless the checkout is already known to be dirty.
    A project that is not itself the top of a git checkout (a release
    archive, or a folder inside some other repository that git would find by
    walking up) has no commit of its own to claim.
    """
    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", "-C", str(project), *args], capture_output=True, text=True,
            timeout=GIT_TIMEOUT_SECONDS, env={**os.environ, "LC_ALL": "C"},
        )

    not_a_checkout = {"state": "not a git checkout of this project"}
    try:
        top = git("rev-parse", "--show-toplevel")
    except FileNotFoundError:
        return not_a_checkout
    if top.returncode != 0:
        if "not a git repository" in top.stderr:
            return not_a_checkout
        raise RuntimeError(f"git failed in {project}: {top.stderr.strip()}")
    if Path(top.stdout.strip()).resolve() != project.resolve():
        return not_a_checkout
    commit = git("rev-parse", "HEAD")
    paths = [*SNAPSHOT_PACKAGES, *SNAPSHOT_LOCKS]
    status = git("status", "--porcelain=v1", "-z", "--no-renames",
                 "--untracked-files=all", "--", *paths)
    inventory = implementation_inventory(project)
    symlinked_paths = {
        path for path in inventory
        if any(part.is_symlink() for part in (path, *path.parents)
               if part != project and part.is_relative_to(project))
    }
    ignored = subprocess.run(
        ["git", "-C", str(project), "check-ignore", "--stdin", "-z"],
        input="".join(f"{path.relative_to(project).as_posix()}\0"
                      for path in inventory if path not in symlinked_paths),
        capture_output=True, text=True, timeout=GIT_TIMEOUT_SECONDS,
    )
    if ignored.returncode not in (0, 1):
        raise RuntimeError(f"git failed in {project}: {ignored.stderr.strip()}")
    try:
        task_relative = task_dir.resolve().relative_to(project.resolve())
    except ValueError:
        task_relative = None
    task_status = None
    if task_relative is not None:
        task_status = git("status", "--porcelain=v1", "-z", "--no-renames",
                          "--untracked-files=all", "--ignored=matching", "--",
                          f":(literal){task_relative.as_posix()}")
    for result in (commit, status, *([task_status] if task_status is not None else [])):
        if result.returncode != 0:
            raise RuntimeError(f"git failed in {project}: {result.stderr.strip()}")
    entries = list(dict.fromkeys([
        entry for result in (status, *([task_status] if task_status is not None else []))
        for entry in result.stdout.split("\0") if entry
    ] + [f"!! {path}" for path in ignored.stdout.split("\0") if path]))
    changes = [{"status": entry[:2], "path": entry[3:]} for entry in entries]
    task_has_symlinks = task_dir.is_symlink() or any(path.is_symlink() for path in task_dir.rglob("*"))
    clean = False if changes else None if (task_relative is None or task_has_symlinks
                                            or symlinked_paths) else True
    record = {"commit": commit.stdout.strip(), "clean": clean, "changes": changes}
    if task_relative is None:
        record["task_state"] = "outside project checkout"
    elif task_has_symlinks:
        record["task_state"] = "contains symbolic links"
    if symlinked_paths:
        record["implementation_state"] = "contains symbolic links"
    return record


def _snapshot_source(task: Task, run_dir: Path, project: Path = PROJECT) -> Path:
    source = run_dir / "source"
    task_dir = source / "task" / task.paths.task_dir.name
    shutil.copytree(task.paths.task_dir, task_dir)
    for path in implementation_inventory(project):
        target = source / "implementation" / path.relative_to(project)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    identities = {}
    for path in sorted(source.rglob("*")):
        if path.is_file():
            identities[path.relative_to(source).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    _write_json(run_dir / "source_identity.json", {
        "sha256": identities, "repository": repository_state(project, task.paths.task_dir),
    })
    return task_dir
