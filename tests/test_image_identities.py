"""The image identity record never changes a trial's outcome.

Harbor 0.25.0 emits ``TrialEvent.AGENT_END`` while the agent environment still
exists, then ``Trial._finalize`` stops that environment (``compose down --rmi
local``) before writing the result and emitting ``TrialEvent.END``.  An
``image inspect`` at END can therefore fail for every role.  The record must
say which identities resolved and which did not, and no diagnostic write may
raise out of a trial: raising there replaces a successful trial's result with
an ExceptionGroup.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import subprocess
import threading
import time

import pytest

from mcp_adapter.image_identity import (
    _image_identities,
    _register_image_hook,
    _retain_image_identities,
    _retain_images_hook,
)
from mcp_adapter.run_evidence import _launch_error_record

DOCKER_ID = "sha256:" + "a" * 64
RETAGGED_ID = "sha256:" + "b" * 64
TRIAL = "Constraint-No-Network__AbC123x"
# Harbor names the agent environment's compose project from the trial name
# (`<trial>__env`, lower-cased); the label below is the one `docker compose`
# stamps on every container of that project.
PROJECT = "constraint-no-network__abc123x__env"


class _Completed:
    def __init__(self, stdout: str) -> None:
        self.stdout = stdout


class FakeDocker:
    """The docker CLI as `subprocess.run` calls it, answering by argument vector.

    A container of the agent's compose project exists when `container_image` is
    given; the tag `hb__...` of an image resolves to `tag_target`. The two differ
    in the test that matters: the tag was moved after the container was created.
    """

    def __init__(self, container_image: str | None = DOCKER_ID, tag_target: str = DOCKER_ID,
                 reference: str = "hb__agent") -> None:
        self.container_image = container_image
        self.tag_target = tag_target
        self.reference = reference
        self.calls: list[list[str]] = []

    def __call__(self, args, **kwargs) -> _Completed:
        self.calls.append(list(args))
        if args[:2] == ["docker", "ps"]:
            assert f"label=com.docker.compose.project={PROJECT}" in args, args
            assert "label=com.docker.compose.service=main" in args, args
            return _Completed("c0ffee\n" if self.container_image else "")
        if args[:3] == ["docker", "container", "inspect"]:
            assert args[-1] == "c0ffee", args
            return _Completed(json.dumps({
                "container": "c0ffee" + "0" * 58, "image_id": self.container_image,
                "reference": self.reference}))
        if args[:3] == ["docker", "image", "inspect"]:
            fmt, target = args[args.index("--format") + 1], args[-1]
            if target.startswith("hb__"):
                return _Completed(json.dumps(self.tag_target))
            assert target == self.container_image, args
            assert fmt == "{{.Os}}/{{.Architecture}}", fmt
            return _Completed("linux/amd64\n")
        raise AssertionError(f"unexpected docker call {args}")


def absent(*_args, **_kwargs) -> _Completed:
    raise subprocess.CalledProcessError(
        1, ["docker", "image", "inspect"], stderr="Error: No such image: hb__x"
    )


def test_an_absent_image_is_recorded_not_raised():
    identities = _image_identities(TRIAL, inspect=absent)
    assert set(identities) == {"agent"}
    assert "docker_config_id" not in identities["agent"]
    assert "CalledProcessError" in identities["agent"]["unavailable"]


def test_the_agent_identity_is_the_image_its_own_container_was_created_from():
    """The identity is the container's own image, even after the tag `hb__...` is re-pointed."""
    docker = FakeDocker(container_image=DOCKER_ID, tag_target=RETAGGED_ID)

    identities = _image_identities(TRIAL, inspect=docker)

    assert identities["agent"] == {
        "image": "hb__agent", "docker_config_id": DOCKER_ID,
        "container": "c0ffee" + "0" * 58, "platform": "linux/amd64",
        "source": "container",
    }
    assert set(identities) == {"agent"}
    assert not any(call[0:3] == ["docker", "image", "inspect"] and call[-1].startswith("hb__")
                   for call in docker.calls), "no identity is read from an image tag"


def test_no_container_means_no_identity_and_no_tag_lookup():
    docker = FakeDocker(container_image=None)

    identities = _image_identities(TRIAL, inspect=docker)

    assert "docker_config_id" not in identities["agent"]
    assert "no container" in identities["agent"]["unavailable"]
    agent_tag_lookups = [call for call in docker.calls
                         if call[:3] == ["docker", "image", "inspect"]
                         and call[-1].startswith("hb__")]
    assert agent_tag_lookups == [], agent_tag_lookups


def test_an_end_pass_keeps_the_identity_an_earlier_pass_resolved(tmp_path):
    first = _retain_image_identities(tmp_path, TRIAL, inspect=FakeDocker())
    assert first["agent"]["docker_config_id"] == DOCKER_ID

    second = _retain_image_identities(tmp_path, TRIAL, inspect=absent)

    assert second["agent"]["docker_config_id"] == DOCKER_ID
    assert json.loads((tmp_path / "images.json").read_text()) == second


def test_an_absent_image_is_written_as_unavailable(tmp_path):
    _retain_image_identities(tmp_path, TRIAL, inspect=absent)

    record = json.loads((tmp_path / "images.json").read_text())
    assert "unavailable" in record["agent"]


def test_a_grouped_failure_record_names_the_underlying_error():
    inner = subprocess.CalledProcessError(
        1, ["docker", "image", "inspect"], stderr="no such image"
    )
    group = ExceptionGroup("unhandled errors in a TaskGroup", [inner])

    record = _launch_error_record("mcp-" + "0" * 32, group, secrets=[])

    assert record["error_type"] == "ExceptionGroup"
    assert record["sub_exceptions"][0]["type"] == "CalledProcessError"
    assert "no such image" in record["sub_exceptions"][0]["message"]


def test_the_group_record_replaces_a_secret_in_the_leaf_message():
    planted = "SECRET-BEDROCK-TOKEN"
    group = ExceptionGroup("group", [RuntimeError(f"failed with {planted}")])

    record = _launch_error_record("mcp-" + "0" * 32, group, secrets=[planted])

    assert planted not in json.dumps(record)


def test_the_inspection_carries_a_timeout():
    """The diagnostic is bounded, so a daemon that stops answering cannot
    hold the trial that asked for the identity."""
    calls = []
    docker = FakeDocker()

    def recording_inspect(args, **kwargs):
        calls.append((args, kwargs))
        return docker(args, **kwargs)

    _image_identities(TRIAL, inspect=recording_inspect)
    assert calls, "the inspection seam was not called"
    for args, kwargs in calls:
        assert kwargs.get("timeout"), (
            f"the docker call {args[:3]} must carry a timeout"
        )


def test_an_unreadable_images_record_does_not_escape(tmp_path):
    """A record that is not readable text is no reason to abandon the diagnostic."""
    (tmp_path / "images.json").write_bytes(b"\xff\xfe not text at all")
    merged = _retain_image_identities(tmp_path, TRIAL, inspect=absent)
    assert "agent" in merged, merged
    assert (tmp_path / "images.json").is_file()


def test_a_slow_inspection_does_not_block_the_event_loop(tmp_path):
    """The diagnostic runs off the event loop's thread, so a slow daemon delays no other coroutine."""
    ticks = 0

    docker = FakeDocker()

    def slow_inspect(*args, **kwargs):
        time.sleep(0.2)
        return docker(*args, **kwargs)

    async def scenario():
        nonlocal ticks
        stop = asyncio.Event()

        async def heartbeat():
            nonlocal ticks
            while not stop.is_set():
                await asyncio.sleep(0.005)
                ticks += 1

        beat = asyncio.create_task(heartbeat())
        await asyncio.sleep(0.05)
        before = ticks
        await _retain_images_hook(tmp_path, TRIAL, inspect=slow_inspect)
        during = ticks - before
        stop.set()
        await beat
        return during

    during = asyncio.run(scenario())
    assert during > 0, "the event loop was blocked by the image inspection"


def test_the_hook_never_raises(tmp_path):
    """A diagnostic failure is recorded, not raised at the trial."""
    def exploding_inspect(*args, **kwargs):
        raise RuntimeError("the daemon is on fire")

    async def scenario():
        return await _retain_images_hook(tmp_path, TRIAL, inspect=exploding_inspect)

    merged = asyncio.run(scenario())
    assert "agent" in merged, merged
    assert "unavailable" in merged["agent"], merged


def test_cancellation_reaches_the_caller_and_is_not_recorded_as_a_diagnostic(tmp_path):
    """The hook never raises for a diagnostic failure, but it passes a cancel on.

    A caller that cancels a launch (the client disconnecting, the control that
    interrupts a run) cancels the trial's tasks, the hook among them. If the
    hook turned that cancellation into a returned "unavailable" record, the
    trial would carry on as though nobody had cancelled it.
    """
    started = threading.Event()

    docker = FakeDocker()

    def slow_inspect(*args, **kwargs):
        started.set()
        time.sleep(0.3)
        return docker(*args, **kwargs)

    async def scenario():
        hook = asyncio.create_task(_retain_images_hook(tmp_path, TRIAL, inspect=slow_inspect))
        # Wait, off the event loop, until the inspection is running in its thread.
        assert await asyncio.to_thread(started.wait, 10)
        hook.cancel()
        try:
            return "returned", await hook
        except asyncio.CancelledError:
            return "cancelled", None

    outcome, value = asyncio.run(scenario())
    assert outcome == "cancelled", f"the hook swallowed the cancellation and returned {value}"


def test_the_image_hook_is_registered_on_both_events(tmp_path):
    """A trial must keep its image identity at both points that can show it."""

    class FakeJob:
        def __init__(self):
            self.registered = []

        def on_agent_ended(self, callback):
            self.registered.append(("on_agent_ended", callback))

        def on_trial_ended(self, callback):
            self.registered.append(("on_trial_ended", callback))

    job = FakeJob()
    docker = FakeDocker()
    _register_image_hook(job, tmp_path, inspect=docker)
    assert sorted(name for name, _ in job.registered) == ["on_agent_ended", "on_trial_ended"]


def test_the_registered_hook_reads_the_container_of_the_trial_that_ended(tmp_path):
    """The hook is handed Harbor's event; the trial it names picks the container."""
    from types import SimpleNamespace

    class FakeJob:
        def __init__(self):
            self.callbacks = []

        def on_agent_ended(self, callback):
            self.callbacks.append(callback)

        def on_trial_ended(self, callback):
            self.callbacks.append(callback)

    job = FakeJob()
    _register_image_hook(job, tmp_path, inspect=FakeDocker())

    asyncio.run(job.callbacks[0](SimpleNamespace(trial_name=TRIAL)))

    record = json.loads((tmp_path / "images.json").read_text())
    assert record["agent"]["docker_config_id"] == DOCKER_ID, record


def _docker_daemon_answers() -> bool:
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@pytest.mark.skipif(not _docker_daemon_answers(), reason="needs a Docker daemon")
def test_a_retagged_image_does_not_change_the_identity_a_real_container_recorded(tmp_path):
    """The behaviour against a real daemon: two images, one container, a moved tag.

    The container is created from image A under the name `rs-identity-test:run`;
    the name is then moved to image B. The record must name A, the image the
    container was created from. Images are built with `docker import` from small
    tarballs, so the test needs no registry and no network.
    """
    import io
    import tarfile
    import uuid

    suffix = uuid.uuid4().hex[:10]
    name = f"rs-identity-test-{suffix}"
    trial = f"identity-test__{suffix}"
    project = f"{trial}__env"

    def tarball(content: bytes) -> bytes:
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as archive:
            info = tarfile.TarInfo("marker")
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
        return buffer.getvalue()

    def docker(*args: str, stdin: bytes | None = None) -> str:
        return subprocess.run(
            ["docker", *args], input=stdin, capture_output=True, check=True, timeout=120,
        ).stdout.decode().strip()

    container = None
    try:
        image_a = docker("import", "-", f"{name}:run", stdin=tarball(b"image A"))
        container = docker(
            "create", "--label", f"com.docker.compose.project={project}",
            "--label", "com.docker.compose.service=main", f"{name}:run", "/marker",
        )
        image_b = docker("import", "-", f"{name}:run", stdin=tarball(b"image B"))
        assert image_a != image_b
        assert docker("image", "inspect", "--format", "{{.Id}}", f"{name}:run") == image_b

        identities = _image_identities(trial)

        assert identities["agent"]["docker_config_id"] == image_a, identities["agent"]
        assert identities["agent"]["container"] == container
        assert identities["agent"]["source"] == "container"
    finally:
        if container:
            docker("rm", "-f", container)
        for reference in (f"{name}:run", image_a if "image_a" in dir() else ""):
            if reference:
                subprocess.run(["docker", "rmi", "-f", reference], capture_output=True, timeout=60)
