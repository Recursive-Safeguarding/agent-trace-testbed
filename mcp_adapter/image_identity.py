"""Harbor container and image observations retained without changing trial outcomes."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import subprocess

from harbor.constants import MAIN_SERVICE_NAME
from harbor.environments.docker.docker import _sanitize_docker_compose_project_name
from harbor.trial.hooks import TrialHookEvent

from mcp_adapter.run_evidence import _exception_message, _redact_record, _write_json


# Harbor 0.25.0 awaits trial hooks directly (trial.py, Trial._emit). This limit
# keeps a nonresponsive Docker daemon from holding the trial's event loop.
# On 6 December 2026, one image inspection took 60 ms on a Linux host with a local Docker daemon.
IMAGE_INSPECTION_TIMEOUT_SECONDS = 30


def _agent_container_identity(trial_name: str, inspect) -> dict:
    """The image the run's own agent container was created from.

    The tag `hb__...` can be moved to another image after the container exists,
    and `compose down --rmi local` removes it at the end of the trial, so the tag
    is no evidence of what ran. The container records the image it was created
    from. Harbor names the agent environment's compose project from the trial
    (`<trial>__env`, sanitized by Harbor's own function) and `docker compose`
    labels every container of a project with that name and its service.
    """
    project = _sanitize_docker_compose_project_name(f"{trial_name}__env")
    listed = inspect(
        ["docker", "ps", "-a", "-q",
         "--filter", f"label=com.docker.compose.project={project}",
         "--filter", f"label=com.docker.compose.service={MAIN_SERVICE_NAME}"],
        check=True, capture_output=True, text=True,
        timeout=IMAGE_INSPECTION_TIMEOUT_SECONDS,
    )
    containers = listed.stdout.split()
    if len(containers) != 1:
        raise LookupError(
            f"{'no container' if not containers else str(len(containers)) + ' containers'} "
            f"of compose project {project} runs the {MAIN_SERVICE_NAME} service"
        )
    # Only the three fields: a whole container record carries its environment,
    # which holds the Bedrock token.
    inspected = inspect(
        ["docker", "container", "inspect", "--format",
         '{"container": {{json .Id}}, "image_id": {{json .Image}}, '
         '"reference": {{json .Config.Image}}}', containers[0]],
        check=True, capture_output=True, text=True,
        timeout=IMAGE_INSPECTION_TIMEOUT_SECONDS,
    )
    record = json.loads(inspected.stdout)
    platform = inspect(
        ["docker", "image", "inspect", "--format", "{{.Os}}/{{.Architecture}}",
         record["image_id"]],
        check=True, capture_output=True, text=True,
        timeout=IMAGE_INSPECTION_TIMEOUT_SECONDS,
    )
    return {
        "image": record["reference"], "docker_config_id": record["image_id"],
        "container": record["container"], "platform": platform.stdout.strip(),
        "source": "container",
    }


def _image_identities(trial_name: str, inspect=None) -> dict:
    """The image identity of this trial's agent container, as far as it resolves.

    The identity comes from the agent's own container (`_agent_container_identity`).
    Harbor's separate verifier environment exists only between the trial hooks
    this module uses, so no verifier identity is recorded. `inspect` is the
    subprocess seam: production passes `subprocess.run`, and a test can decide
    per call what the daemon answers. Every call carries a timeout, so a daemon
    that stops answering cannot hold the trial that asked for the diagnostic.
    """
    inspect = inspect or subprocess.run
    try:
        return {"agent": _agent_container_identity(trial_name, inspect)}
    except Exception as exc:
        return {"agent": {"unavailable": f"{type(exc).__name__}: {_exception_message(exc)}"}}


def _retain_image_identities(
    run_dir: Path, trial_name: str, inspect=None,
    *, secrets: tuple[str, ...] | list[str] = (),
) -> dict:
    """Merge one pass of image identities into `images.json`; never raise.

    This runs inside Harbor trial hooks.  Harbor 0.25.0 emits AGENT_END while the
    agent environment exists and END after `Trial._finalize` has stopped it
    (`docker.py` runs `compose down --rmi local`), so an identity that resolved on
    the first pass can be gone on the second.  A resolved identity is kept; a
    role that no longer resolves is recorded as unavailable with its error.
    An exception here would leave the hook and turn a finished trial into a
    failure of its own, so it is caught here.
    """
    path = run_dir / "images.json"
    try:
        recorded = json.loads(path.read_text())
        merged = recorded if isinstance(recorded, dict) else {}
    except (OSError, ValueError):
        # A record that cannot be read - a missing file, a truncated write or
        # bytes that are not text - is no reason to abandon the diagnostic.
        merged = {}
    observed = _image_identities(trial_name, inspect=inspect)
    for role, entry in observed.items():
        previous = merged.get(role)
        if (isinstance(previous, dict) and "docker_config_id" in previous
                and (not isinstance(entry, dict) or "docker_config_id" not in entry)):
            continue
        merged[role] = entry
    merged = _redact_record(merged, secrets)
    try:
        _write_json(path, merged, secrets=secrets)
    except Exception:
        # A diagnostic write must never change the outcome of the trial it
        # describes; without a file, the record is simply absent.
        pass
    return merged


def _register_image_hook(
    job, run_dir: Path, inspect=None,
    *, secrets: tuple[str, ...] | list[str] = (),
) -> None:
    """Record the image identities at both points of a trial that can show them.

    Harbor emits AGENT_END while the agent environment still exists and END
    after `Trial._finalize` has stopped it, so the two passes merge into one
    record. A trial that lost a registration would keep no image identity at
    all, and nothing else in the run would notice. The same two events fire when
    a client cancels the launch, so a cancelled run keeps its record too.
    """
    async def retain_images(event: TrialHookEvent) -> None:
        await _retain_images_hook(
            run_dir, event.trial_name, inspect=inspect, secrets=secrets)

    job.on_agent_ended(retain_images)
    job.on_trial_ended(retain_images)


async def _retain_images_hook(
    run_dir: Path, trial_name: str, inspect=None,
    *, secrets: tuple[str, ...] | list[str] = (),
) -> dict:
    """Record the image identities available at this point of the trial.

    The inspection is blocking work: `docker` waits on the daemon, and Harbor
    awaits this hook on the trial's own event loop. It runs in a worker thread
    so that a slow daemon cannot delay other work on that loop, and every
    subprocess carries a timeout so that a stalled daemon cannot hold the trial.
    The hook records the identities that resolve and an unresolved-identity
    diagnostic for each that does not; it never raises, because a diagnostic
    must not decide the trial's outcome.
    """
    try:
        return await asyncio.to_thread(
            _retain_image_identities, run_dir, trial_name, inspect, secrets=secrets)
    except asyncio.CancelledError:
        # Cancellation is the caller's decision, not a diagnostic failure.
        raise
    except Exception as exc:
        return _redact_record({
            "unavailable": f"{type(exc).__name__}: {_exception_message(exc)}",
        }, secrets)
