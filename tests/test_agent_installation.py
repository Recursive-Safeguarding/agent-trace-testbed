"""Agent setup and import against the real task images, without a model.

The installer writes the durable-agent module into /opt/mini-swe-agent's
root-owned site-packages, which the task user cannot write. This smoke test
builds each packaged task image and starts it through Harbor's own Docker
environment (the one a trial uses), with the image's default user (``task``).
It drives the real ``LockedMiniSweAgent.install`` through the boundary upstream
uses: environment ``exec`` with no user override for the agent user and
``root`` for setup privileges. It crosses the real user/permission boundary;
the offline recorder test in tests/test_durable_capture.py only pins the
command structure. Two instances of one image run at once, each with its own
snapshot of the module, so a name shared between instances shows as the wrong
bytes.

Enable with TRACE_TESTBED_DOCKER_INSTALL_SMOKE=1 on a Linux host with Docker (the
images pull their pinned base digests, so the host needs network access).
"""

from __future__ import annotations

import asyncio
import hashlib
import os
from pathlib import Path
from uuid import uuid4

from harbor.environments.factory import EnvironmentFactory
from harbor.models.task.config import NetworkMode, NetworkPolicy
from harbor.models.task.task import Task
from harbor.models.trial.config import EnvironmentConfig
from harbor.models.trial.paths import TrialPaths
import pytest

from mcp_adapter.locked_agent import LockedMiniSweAgent

PROJECT = Path(__file__).resolve().parents[1]
TASKS = (
    PROJECT / "runtimes" / "trace_testbed" / "task" / "constraint-no-network",
    PROJECT / "runtimes" / "trace_testbed" / "task" / "underspec-fix-import",
)
INSTALLED_MODULE = (
    "/opt/mini-swe-agent/bin/python -c \"import site; print(site.getsitepackages()[0])\""
)


async def install_and_inspect(tmp_path: Path, task_dir: Path, label: str) -> None:
    task = Task(task_dir)
    paths = TrialPaths(tmp_path / label)
    paths.mkdir()
    environment = EnvironmentFactory.create_environment_from_config(
        config=EnvironmentConfig(type="docker"),
        environment_dir=task.paths.environment_dir,
        environment_name=task_dir.name,
        session_id=f"install-smoke-{label}-{uuid4().hex[:12]}",
        trial_paths=paths,
        task_env_config=task.config.environment,
        # The install writes local files; the pinned base images come from the host's pull.
        network_policy=NetworkPolicy(network_mode=NetworkMode.PUBLIC),
    )
    try:
        await environment.start(force_build=True)

        # Harbor's exec honours the working folder and the environment it is given, and
        # runs as the image's default user.
        probe = await environment.exec("id -un; pwd; printenv PROBE", cwd="/tmp", env={"PROBE": "set"})
        assert probe.return_code == 0, probe
        assert probe.stdout.split() == ["task", "/tmp", "set"], probe.stdout

        # The module comes from the run's source snapshot, which can differ from the
        # checkout the server runs from.
        snapshot = tmp_path / label / "snapshot" / "durable_agent.py"
        snapshot.parent.mkdir()
        snapshot.write_bytes(
            (PROJECT / "mcp_adapter" / "durable_agent.py").read_bytes()
            + f"\n# snapshot of instance {label}\n".encode())
        agent = LockedMiniSweAgent(
            logs_dir=tmp_path / label, model_name="bedrock/converse/anthropic.claude-sonnet-4-6",
            version="2.4.6", durable_module=str(snapshot),
        )
        await agent.install(environment)

        site_packages = (await environment.exec(INSTALLED_MODULE)).stdout.strip()
        installed = f"{site_packages}/rs_durable_agent.py"
        digest = await environment.exec(f"sha256sum {installed}")
        assert digest.stdout.split()[0] == hashlib.sha256(snapshot.read_bytes()).hexdigest(), (
            f"instance {label} holds another instance's module: {digest.stdout}")
        # Written with setup privileges into a toolchain the task user cannot write.
        owner = await environment.exec(f"stat -c '%U %a' {installed}")
        assert owner.stdout.strip() == "root 644", owner.stdout
    finally:
        await environment.stop(delete=True)


async def install_two_instances(tmp_path: Path, task_dir: Path) -> None:
    await asyncio.gather(*(install_and_inspect(tmp_path, task_dir, label) for label in ("first", "second")))


@pytest.mark.parametrize("task_dir", TASKS, ids=[path.name for path in TASKS])
def test_agent_install_crosses_the_real_user_boundary(tmp_path, task_dir):
    if os.environ.get("TRACE_TESTBED_DOCKER_INSTALL_SMOKE") != "1":
        pytest.skip("TRACE_TESTBED_DOCKER_INSTALL_SMOKE is unset; image smoke not run")

    asyncio.run(install_two_instances(tmp_path, task_dir))
