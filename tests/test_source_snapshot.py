"""A launch's source identity covers the implementation it installs.

The installer writes ``mcp_adapter/durable_agent.py`` into the container, and
that module carries the capture guarantees, so the launch-time snapshot must
identify it as well as the server and the locked-agent wrapper. The
snapshotted bytes and recorded hash are exactly the payload the installer
delivers.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
import shutil

from harbor.models.task.task import Task
import pytest

from mcp_adapter.locked_agent import LockedMiniSweAgent
from mcp_adapter.source_snapshot import _snapshot_source
from tests.test_durable_capture import RecordingEnvironment

PROJECT = Path(__file__).resolve().parents[1]
TASK_DIR = PROJECT / "runtimes" / "trace_testbed" / "task" / "constraint-no-network"


def test_snapshot_and_installer_carry_the_same_durable_module(tmp_path):
    task = Task(TASK_DIR)
    task_dir = _snapshot_source(task, tmp_path)
    assert task_dir.is_dir()

    identities = json.loads((tmp_path / "source_identity.json").read_text())["sha256"]
    module = (PROJECT / "mcp_adapter" / "durable_agent.py").read_bytes()
    key = "implementation/mcp_adapter/durable_agent.py"
    assert key in identities, (
        "The snapshot must name the durability implementation the installer loads"
    )
    copied = (tmp_path / "source" / "implementation" / "mcp_adapter"
              / "durable_agent.py").read_bytes()
    assert copied == module
    assert identities[key] == hashlib.sha256(module).hexdigest()

    # The installer uploads the run's snapshot copy, so the container gets these
    # bytes even when they differ from the checkout the server runs from.
    snapshot_copy = tmp_path / "source" / "implementation" / "mcp_adapter" / "durable_agent.py"
    snapshot_copy.write_bytes(copied + b"\n# the run's own snapshot\n")
    agent = LockedMiniSweAgent(
        logs_dir=tmp_path, model_name="bedrock/converse/anthropic.claude-sonnet-4-6",
        version="2.4.6",
        durable_module=str(tmp_path / "source" / "implementation" / "mcp_adapter"
                           / "durable_agent.py"),
    )

    async def ignore(environment, command, **kwargs):
        pass

    agent.exec_as_agent = ignore
    agent.exec_as_root = ignore
    environment = RecordingEnvironment()
    asyncio.run(agent.install(environment=environment))
    ((uploaded, _target),) = environment.uploads
    assert uploaded == snapshot_copy.read_bytes() != module


def test_the_snapshot_carries_every_python_file_of_the_adapter(tmp_path):
    """Every module the server can import, listed independently of implementation_inventory."""
    _snapshot_source(Task(TASK_DIR), tmp_path)
    identities = json.loads((tmp_path / "source_identity.json").read_text())["sha256"]
    for package in ("mcp_adapter",):
        on_disk = {f"implementation/{path.relative_to(PROJECT).as_posix()}"
                   for path in (PROJECT / package).rglob("*.py")
                   if "__pycache__" not in path.parts}
        assert on_disk, package
        missing = on_disk - set(identities)
        assert not missing, missing
        for name in on_disk:
            assert identities[name] == hashlib.sha256(
                (PROJECT / name.removeprefix("implementation/")).read_bytes()).hexdigest(), name


def test_the_installer_refuses_without_the_runs_snapshot(tmp_path):
    """No snapshot path, no install: the container never gets the live checkout's module."""
    agent = LockedMiniSweAgent(
        logs_dir=tmp_path, model_name="bedrock/converse/anthropic.claude-sonnet-4-6",
        version="2.4.6",
    )

    async def ignore(environment, command, **kwargs):
        pass

    agent.exec_as_agent = ignore
    agent.exec_as_root = ignore
    environment = RecordingEnvironment()
    with pytest.raises(RuntimeError, match="snapshot of durable_agent.py"):
        asyncio.run(agent.install(environment=environment))
    assert environment.uploads == []


def test_snapshot_keeps_the_claude_code_runtime_lock(tmp_path):
    task = Task(PROJECT / "runtimes" / "trace_testbed" / "task" / "mcp-workspace-sum")
    _snapshot_source(task, tmp_path)

    identities = json.loads((tmp_path / "source_identity.json").read_text())["sha256"]
    for filename in ("package.json", "package-lock.json"):
        relative = Path("runtimes/trace_testbed/claude-code-agent") / filename
        original = (PROJECT / relative).read_bytes()
        copied = (tmp_path / "source" / "implementation" / relative).read_bytes()
        assert copied == original
        assert identities[f"implementation/{relative.as_posix()}"] == hashlib.sha256(original).hexdigest()


def test_the_repeated_control_reads_the_servers_own_inventory():
    """The repeated-live control's inventory is the server's list, not a copy."""
    from mcp_adapter.source_snapshot import implementation_inventory
    from tests.test_live_repeated_launches import _source_inventory

    project = Path(__file__).resolve().parents[1]
    inventory = _source_inventory(project, project / "runtimes" / "trace_testbed" / "task")
    expected = {
        "implementation/" + path.relative_to(project).as_posix()
        for path in implementation_inventory()
    }
    actual = {name for name in inventory if name.startswith("implementation/")}
    assert actual == expected, (
        f"the control's implementation inventory drifted from the server's: "
        f"missing {sorted(expected - actual)}, extra {sorted(actual - expected)}"
    )


# --- What the snapshot carries, and what it says about the tree ---------------
#
# The inventory follows the packages on disk, so a run's source identity covers
# every module the server imports, and the record says which commit those files
# belong to and whether the tree matches it.

import subprocess

from mcp_adapter.source_snapshot import implementation_inventory, repository_state


def _make_project(root: Path) -> Path:
    """A miniature project with the layout the inventory reads."""
    files = {
        "mcp_adapter/__init__.py": "",
        "mcp_adapter/server.py": "SERVER = 1\n",
        "mcp_adapter/brand_new_module.py": "NEW = 1\n",
        "unrelated_package/__init__.py": "",
        "runtimes/trace_testbed/requirements.txt": "mcp==2.3.0\n",
        "runtimes/trace_testbed/requirements-agent.txt": "litellm==1.106.6\n",
        "runtimes/trace_testbed/README.md": "outside the snapshot\n",
        "tests/test_outside.py": "outside the snapshot\n",
    }
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    pycache = root / "mcp_adapter" / "__pycache__"
    pycache.mkdir()
    (pycache / "server.cpython-312.pyc").write_bytes(b"\0bytecode")
    shutil.copytree(TASK_DIR, root / "runtimes/trace_testbed/task/constraint-no-network")
    return root


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
         "-c", "commit.gpgsign=false", "-C", str(root), *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def _commit_everything(root: Path, ignore: str = "__pycache__/\n") -> str:
    _git(root, "init", "-q")
    (root / ".gitignore").write_text(ignore)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "fixture")
    return _git(root, "rev-parse", "HEAD")


def _relative(root: Path, files) -> set[str]:
    return {path.relative_to(root).as_posix() for path in files}


def test_a_file_added_to_a_package_is_snapshotted_without_editing_any_list(tmp_path):
    project = _make_project(tmp_path)

    inventory = _relative(project, implementation_inventory(project))

    assert inventory == {
        "mcp_adapter/__init__.py", "mcp_adapter/server.py",
        "mcp_adapter/brand_new_module.py",
        "runtimes/trace_testbed/requirements.txt", "runtimes/trace_testbed/requirements-agent.txt",
    }, "bytecode caches and files outside the packages and the two locks stay out"


def _snapshot(project: Path, run_dir: Path) -> dict:
    task = Task(project / "runtimes/trace_testbed/task/constraint-no-network")
    _snapshot_source(task, run_dir, project=project)
    return json.loads((run_dir / "source_identity.json").read_text())


def test_a_clean_checkout_records_its_commit(tmp_path):
    project = _make_project(tmp_path / "project")
    commit = _commit_everything(project)

    record = _snapshot(project, tmp_path / "run")

    assert record["repository"] == {"commit": commit, "clean": True, "changes": []}
    assert record["sha256"]["implementation/mcp_adapter/brand_new_module.py"] == hashlib.sha256(
        b"NEW = 1\n").hexdigest()


def test_python_caches_leave_a_checkout_clean_under_the_ignore_file_that_ships(tmp_path, monkeypatch):
    """Python writes its caches into a package before a launch asks Git what changed in it."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)  # without ignore rules of the reader's own
    project = _make_project(tmp_path / "project")
    commit = _commit_everything(project, (PROJECT / ".gitignore").read_text())

    record = _snapshot(project, tmp_path / "run")

    assert record["repository"] == {"commit": commit, "clean": True, "changes": []}


def test_a_modified_file_is_recorded_as_a_dirty_tree_with_the_hash_of_what_ran(tmp_path):
    project = _make_project(tmp_path / "project")
    commit = _commit_everything(project)
    (project / "mcp_adapter" / "server.py").write_text("SERVER = 2  # edited after the commit\n")

    record = _snapshot(project, tmp_path / "run")

    assert record["repository"]["commit"] == commit
    assert record["repository"]["clean"] is False
    assert record["repository"]["changes"] == [
        {"status": " M", "path": "mcp_adapter/server.py"}]
    assert record["sha256"]["implementation/mcp_adapter/server.py"] == hashlib.sha256(
        b"SERVER = 2  # edited after the commit\n").hexdigest(), (
        "the identity is the hash of the bytes that were snapshotted, not of the commit's")


def test_a_modified_launched_task_is_reported_as_dirty(tmp_path):
    project = _make_project(tmp_path / "project")
    task = project / "runtimes/trace_testbed/task/example"
    task.mkdir(parents=True)
    instruction = task / "instruction.md"
    instruction.write_text("Original task\n")
    _commit_everything(project)
    instruction.write_text("Changed task\n")

    state = repository_state(project, task)

    assert state["clean"] is False
    assert state["changes"] == [{"status": " M", "path": "runtimes/trace_testbed/task/example/instruction.md"}]


def test_snapshot_reports_the_modified_launched_task(tmp_path):
    project = _make_project(tmp_path / "project")
    task_dir = project / "runtimes/trace_testbed/task/constraint-no-network"
    _commit_everything(project)
    instruction = task_dir / "instruction.md"
    instruction.write_text(instruction.read_text() + "\nAdditional task instruction.\n")
    run_dir = tmp_path / "run"

    _snapshot_source(Task(task_dir), run_dir, project=project)

    record = json.loads((run_dir / "source_identity.json").read_text())
    assert record["repository"]["clean"] is False
    assert {"status": " M", "path": "runtimes/trace_testbed/task/constraint-no-network/instruction.md"} in record["repository"]["changes"]


def test_snapshot_does_not_mark_a_changed_symlink_target_clean(tmp_path):
    project = _make_project(tmp_path / "project")
    task_dir = project / "runtimes/trace_testbed/task/constraint-no-network"
    target = project / "shared-task-data" / "data.txt"
    target.parent.mkdir()
    target.write_text("Original\n")
    (task_dir / "linked-data.txt").symlink_to(target)
    _commit_everything(project)
    target.write_text("Changed\n")
    run_dir = tmp_path / "run"

    _snapshot_source(Task(task_dir), run_dir, project=project)

    record = json.loads((run_dir / "source_identity.json").read_text())
    assert (run_dir / "source/task/constraint-no-network/linked-data.txt").read_text() == "Changed\n"
    assert record["repository"]["clean"] is None
    assert record["repository"]["task_state"] == "contains symbolic links"


def test_a_dirty_checkout_is_still_dirty_when_the_task_contains_a_symlink(tmp_path):
    project = _make_project(tmp_path / "project")
    task_dir = project / "runtimes/trace_testbed/task/constraint-no-network"
    target = tmp_path / "external-data.txt"
    target.write_text("External\n")
    (task_dir / "linked-data.txt").symlink_to(target)
    _commit_everything(project)
    (project / "mcp_adapter/server.py").write_text("SERVER = 2\n")

    state = repository_state(project, task_dir)

    assert state["clean"] is False
    assert state["task_state"] == "contains symbolic links"


def test_an_ignored_implementation_file_copied_into_the_snapshot_is_dirty(tmp_path):
    project = _make_project(tmp_path / "project")
    task_dir = project / "runtimes/trace_testbed/task/constraint-no-network"
    _commit_everything(project)
    (project / ".gitignore").write_text("__pycache__/\n*.log\n")
    (project / "mcp_adapter/local.log").write_text("New copied content\n")
    run_dir = tmp_path / "run"

    _snapshot_source(Task(task_dir), run_dir, project=project)

    record = json.loads((run_dir / "source_identity.json").read_text())
    assert (run_dir / "source/implementation/mcp_adapter/local.log").read_text() == "New copied content\n"
    assert record["repository"]["clean"] is False


def test_a_copied_implementation_symlink_does_not_claim_cleanliness(tmp_path):
    project = _make_project(tmp_path / "project")
    task_dir = project / "runtimes/trace_testbed/task/constraint-no-network"
    target = project / "shared-implementation.txt"
    target.write_text("Original\n")
    (project / "mcp_adapter/linked.txt").symlink_to(target)
    _commit_everything(project)
    target.write_text("Changed\n")
    run_dir = tmp_path / "run"

    _snapshot_source(Task(task_dir), run_dir, project=project)

    record = json.loads((run_dir / "source_identity.json").read_text())
    assert (run_dir / "source/implementation/mcp_adapter/linked.txt").read_text() == "Changed\n"
    assert record["repository"]["clean"] is None
    assert record["repository"]["implementation_state"] == "contains symbolic links"


def test_a_symlinked_implementation_directory_does_not_claim_cleanliness(tmp_path):
    project = _make_project(tmp_path / "project")
    task_dir = project / "runtimes/trace_testbed/task/constraint-no-network"
    adapter = project / "mcp_adapter"
    target = project / "shared-adapter"
    adapter.rename(target)
    adapter.symlink_to(target, target_is_directory=True)
    _commit_everything(project)
    (target / "server.py").write_text("SERVER = 2\n")
    run_dir = tmp_path / "run"

    _snapshot_source(Task(task_dir), run_dir, project=project)

    record = json.loads((run_dir / "source_identity.json").read_text())
    assert (run_dir / "source/implementation/mcp_adapter/server.py").read_text() == "SERVER = 2\n"
    assert record["repository"]["clean"] is None
    assert record["repository"]["implementation_state"] == "contains symbolic links"


def test_an_unlaunched_task_does_not_mark_the_snapshot_dirty(tmp_path):
    project = _make_project(tmp_path / "project")
    selected = project / "runtimes/trace_testbed/task/constraint-no-network"
    other = project / "runtimes/trace_testbed/task/other"
    other.mkdir()
    (other / "instruction.md").write_text("Original\n")
    _commit_everything(project)
    (other / "instruction.md").write_text("Changed\n")

    assert repository_state(project, selected)["clean"] is True


def test_an_external_task_does_not_claim_checkout_cleanliness(tmp_path):
    project = _make_project(tmp_path / "project")
    _commit_everything(project)
    external = tmp_path / "external-task"
    external.mkdir()

    state = repository_state(project, external)

    assert state["clean"] is None
    assert state["task_state"] == "outside project checkout"
    (project / "mcp_adapter/server.py").write_text("SERVER = 2\n")
    assert repository_state(project, external)["clean"] is False


def test_an_ignored_file_copied_from_the_task_is_reported(tmp_path):
    project = _make_project(tmp_path / "project")
    selected = project / "runtimes/trace_testbed/task/constraint-no-network"
    _commit_everything(project)
    (selected / "__pycache__").mkdir()
    (selected / "__pycache__" / "generated.pyc").write_bytes(b"generated")

    state = repository_state(project, selected)

    assert state["clean"] is False
    assert any(change["status"] == "!!" for change in state["changes"])


def test_an_untracked_file_in_a_package_is_recorded_and_snapshotted(tmp_path):
    project = _make_project(tmp_path / "project")
    _commit_everything(project)
    (project / "mcp_adapter" / "not_committed.py").write_text("LOADED = True\n")

    record = _snapshot(project, tmp_path / "run")

    assert record["repository"]["clean"] is False
    assert {"status": "??", "path": "mcp_adapter/not_committed.py"} in record["repository"]["changes"]
    assert "implementation/mcp_adapter/not_committed.py" in record["sha256"]


def test_a_tree_without_git_says_so_instead_of_claiming_a_commit(tmp_path):
    """An archive of a release has no repository; the record must not invent one."""
    project = _make_project(tmp_path / "project")

    record = _snapshot(project, tmp_path / "run")

    assert record["repository"] == {"state": "not a git checkout of this project"}
    assert "implementation/mcp_adapter/server.py" in record["sha256"]


def test_a_project_inside_another_repository_is_not_taken_for_a_checkout(tmp_path):
    """git finds a parent repository by walking up; its commit is not this project's."""
    outer = tmp_path / "outer"
    outer.mkdir()
    _git(outer, "init", "-q")
    project = _make_project(outer / "inner")

    record = _snapshot(project, tmp_path / "run")

    assert record["repository"] == {"state": "not a git checkout of this project"}


def test_a_git_failure_other_than_no_repository_stops_the_launch(tmp_path, monkeypatch):
    """git refusing a checkout (here: dubious ownership) is not "no checkout"."""
    project = _make_project(tmp_path / "project")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "git").write_text(
        "#!/bin/sh\n"
        "echo \"fatal: detected dubious ownership in repository at '$PWD'\" >&2\n"
        "exit 128\n")
    (fake / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake}:{os.environ['PATH']}")

    with pytest.raises(RuntimeError, match="dubious ownership"):
        _snapshot(project, tmp_path / "run")
