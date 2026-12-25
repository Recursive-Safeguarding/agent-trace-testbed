"""Redacted launch records, retained trajectories and trace reports."""

from __future__ import annotations

from datetime import datetime, timezone
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import traceback
from typing import Any

from harbor.models.trial.error_policy import policy_for
from harbor.models.trial.paths import TrialPaths
from harbor.models.trial.result import ExceptionInfo, TrialResult
from harbor.models.trajectories import Trajectory

from mcp_adapter.capture_census import strict_loads
from mcp_adapter.errors import TrialFailedError
from mcp_adapter.json_files import write_json_atomically
from mcp_adapter.task_agents import AGENTS_BY_IMPORT_PATH
from mcp_adapter.trace_report import score_trace as score_atif


REDACTED = "[REDACTED]"
SCORE_FORMAT = "task-verifier-validity-v1"


def no_follow(name: str, flags: int) -> int:
    """`open`'s `opener` for a path the task container can write: a link is not followed.

    `open(path, "rb", opener=no_follow)` raises OSError for a symbolic link, where
    `Path.read_bytes` would read the file the link names. A pipe opens without
    blocking, so it cannot stall the host.
    """
    return os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK)


def _redact_record(value: Any, secrets: tuple[str, ...] | list[str]) -> Any:
    """Scrub decoded string leaves and keys; preserve scalars and reject collisions."""
    # One alternation, longest secret first: at a position where one secret holds
    # another, the regex takes the longer, whatever order the caller listed them in.
    values = sorted({secret for secret in secrets if secret}, key=len, reverse=True)
    pattern = re.compile("|".join(map(re.escape, values))) if values else None

    def redact(item: Any) -> Any:
        if isinstance(item, str):
            return pattern.sub(REDACTED, item) if pattern else item
        if isinstance(item, list):
            return [redact(child) for child in item]
        if isinstance(item, dict):
            redacted = {}
            for key, child in item.items():
                redacted_key = redact(key)
                if redacted_key in redacted:
                    raise ValueError("Redaction would merge distinct record keys")
                redacted[redacted_key] = redact(child)
            return redacted
        return item

    return redact(value)


_JSON_ESCAPE = re.compile(r'\\(?:u[0-9a-fA-F]{4}|["\\/bfnrt])')


def _contains_secret(text: str, secrets: tuple[str, ...] | list[str]) -> bool:
    """Check each spelling without interpreting embedded documents or rewriting them."""
    while True:
        if any(secret and secret in text for secret in secrets):
            return True
        # Each substitution shortens the search text, even for an escaped backslash.
        text, count = _JSON_ESCAPE.subn(lambda m: json.loads(f'"{m[0]}"'), text)
        if not count:
            return False


def _remove_broken_secrets(text: str, secrets: tuple[str, ...] | list[str]) -> str:
    """Remove a secret that a console broke over lines at its width, together with the line ends inside it."""
    for secret in sorted({secret for secret in secrets if secret}, key=len, reverse=True):
        text = re.sub(r"(?:\r?\n)?".join(map(re.escape, secret)), REDACTED, text)
    return text


def _scrub_job_files(job_dir: Path, secrets: tuple[str, ...] | list[str]) -> None:
    """Scrub every file Harbor retained under the job folder, trial folders included.

    Harbor replaces the secret's literal text in each trial's folder, which leaves
    a secret that a file spells with JSON escapes, and it does not touch the job
    folder around the trials, where its log records a failed trial's message,
    captured output included.
    """
    paths = sorted(job_dir.rglob("*")) if job_dir.is_dir() else ()
    for path in paths:
        _scrub_file(path, secrets)
    for path in paths:
        if stat.S_ISREG(path.lstat().st_mode):
            with open(path, "rb", opener=no_follow) as retained:
                text = retained.read().decode("utf-8", errors="surrogateescape")
            if _contains_secret(text, secrets):
                raise ValueError(f"retained secret in {path}")


def _withheld(text: str, reason: str) -> str:
    """A JSON record standing in for `text`, which cannot be scrubbed: why, its size and digest."""
    raw = text.encode("utf-8", errors="surrogateescape")
    return json.dumps({"withheld": reason, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})


def _members_without_repeats(pairs: list[tuple[str, Any]]) -> dict:
    if len({name for name, _ in pairs}) != len(pairs):
        raise ValueError("repeated member name")
    return dict(pairs)


def _decode_json(text: str) -> Any:
    return json.loads(text, object_pairs_hook=_members_without_repeats)


def _scrub_json(text: str, secrets: tuple[str, ...] | list[str], *, indent: int | None) -> str:
    """One JSON document, scrubbed as decoded keys and strings.

    A document with no secret keeps its bytes. A document that does not decode
    (invalid or truncated JSON, a repeated member name that a parser would drop,
    nesting too deep) or whose keys would merge once scrubbed is replaced by a
    record of why, its size and its digest: its escapes cannot be resolved, so it
    cannot be shown to hold no secret.
    """
    try:
        value = _decode_json(text)
    except (ValueError, RecursionError):
        return _withheld(text, "not decodable as JSON")
    try:
        redacted = _redact_record(value, secrets)
    except ValueError:
        return _withheld(text, "redaction would merge keys")
    scrubbed = text if redacted == value else json.dumps(redacted, indent=indent, sort_keys=True)
    if _contains_secret(scrubbed, secrets):
        return _withheld(text, "nested escaped secret")
    return scrubbed


def _scrub_line(line: str, secrets: tuple[str, ...] | list[str], *, every_line_is_json: bool) -> str:
    if every_line_is_json:
        return _scrub_json(line, secrets, indent=None) if line.strip() else line
    # A text file may hold JSON events (Harbor tees Claude Code's stream into one).
    try:
        is_container = isinstance(_decode_json(line), (dict, list))
    except (ValueError, RecursionError):
        is_container = False
    return _scrub_json(line, secrets, indent=None) if is_container else line


# Claude Code 2.1.336 writes such a line to stderr for a model that is newer than itself: a name, then one JSON record.
_CLAUDE_NOTICE = re.compile(r"(\[claude-code:[a-z_]+\] )(\{.*\})")


def _scrub_claude_console(text: str, secrets: tuple[str, ...] | list[str]) -> str:
    """Harbor tees Claude Code's stream-JSON events and stderr to one file."""
    lines = []
    for line in text.split("\n"):
        if not line.lstrip().startswith(("{", "[")):
            lines.append(_redact_record(line, secrets))
            continue
        notice = _CLAUDE_NOTICE.fullmatch(line)
        name, record = notice.groups() if notice else ("", line)
        try:
            value = _decode_json(record)
            redacted = _redact_record(value, secrets)
        except (ValueError, RecursionError):
            lines.append(_withheld(line, "console event cannot be decoded or redacted"))
            continue
        scrubbed = line if redacted == value else name + json.dumps(redacted, sort_keys=True)
        lines.append(_withheld(line, "nested escaped secret") if _contains_secret(scrubbed, secrets) else scrubbed)
    return "\n".join(lines)


def _scrub_file(path: Path, secrets: tuple[str, ...] | list[str]) -> None:
    """Scrub one retained file in place, by what the file is.

    A `.json` file is one document and a `.jsonl` file is one document per
    line: each is decoded, its keys and strings are scrubbed, and a document
    that cannot be scrubbed is withheld (`_scrub_json`). Claude Code's console
    records JSON events and stderr on separate lines. Any other file is
    decoded as one JSON document when possible. JSON-looking text that cannot
    be decoded is withheld; ordinary text is scrubbed literally, and a line of
    it that decodes as a JSON object or array is also scrubbed as decoded
    strings. A link, a pipe or a directory is left as it is, and a changed file
    is replaced by a new file, never written through.
    """
    if not any(secrets):
        return
    try:
        mode = path.lstat().st_mode
        if not stat.S_ISREG(mode):
            return
        with open(path, "rb", opener=no_follow) as retained:
            text = retained.read().decode("utf-8", errors="surrogateescape")
    except PermissionError:
        raise
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.EISDIR, errno.ENXIO}:
            return
        raise
    suffix = path.suffix.lower()
    if suffix == ".json":
        scrubbed = _scrub_json(text, secrets, indent=2)
    elif suffix == ".jsonl":
        scrubbed = "\n".join(
            _scrub_line(line, secrets, every_line_is_json=True)
            for line in text.split("\n"))
    elif path.name == "claude-code.txt":
        scrubbed = _scrub_claude_console(text, secrets)
    else:
        try:
            _decode_json(text)
        except (ValueError, RecursionError):
            if text.lstrip().startswith(("{", "[")):
                scrubbed = _withheld(text, "not decodable as JSON")
            else:
                scrubbed = _redact_record(_remove_broken_secrets(text, secrets), secrets)
                scrubbed = "\n".join(
                    _scrub_line(line, secrets, every_line_is_json=False)
                    for line in scrubbed.split("\n"))
        else:
            scrubbed = _scrub_json(text, secrets, indent=2)
    if scrubbed != text:
        # A new file renamed over the name, so a hardlink's other names are untouched.
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as replacement:
            replacement.write(scrubbed.encode("utf-8", errors="surrogateescape"))
        shutil.copymode(path, replacement.name)
        os.replace(replacement.name, path)


def _write_json(path: Path, value: Any, secrets: tuple[str, ...] | list[str] = ()) -> Any:
    """Write and return the same scrubbed record, including MCP response data."""
    value = _redact_record(value, secrets)
    write_json_atomically(path, value)
    return value


def _exception_leaves(exc: BaseException) -> list[dict]:
    """Flatten nested exception groups into the errors a caller can act on.

    Harbor runs trials inside a task group, so a failure in one of its hooks
    reaches the MCP caller wrapped: `str(ExceptionGroup)` says only
    "unhandled errors in a TaskGroup (1 sub-exception)".  The leaf errors are
    the diagnostic; the wrapper is not.
    """
    leaves: list[dict] = []
    pending = [exc]
    while pending:
        current = pending.pop(0)
        children = getattr(current, "exceptions", None)
        if children:
            pending = list(children) + pending
            continue
        if isinstance(current, TrialFailedError):
            leaves.append({"type": current.exception_type, "message": current.exception_message})
            continue
        leaves.append({"type": type(current).__name__, "message": _exception_message(current)})
    return leaves


def _exception_message(exc: BaseException) -> str:
    """The exception's own text, plus captured stderr where the type keeps it.

    `str(CalledProcessError)` names the command and exit status but drops the
    daemon's message, which is the part that says why the image is absent.
    """
    message = str(exc)
    stderr = getattr(exc, "stderr", None)
    if isinstance(stderr, bytes):
        stderr = stderr.decode(errors="replace")
    if stderr and str(stderr).strip() and str(stderr).strip() not in message:
        message = f"{message}: {str(stderr).strip()}"
    return message


def _launch_error_record(
    run_id: str, exc: BaseException, secrets: tuple[str, ...] | list[str] = ()
) -> dict:
    """The retained failure record: the exception, plus the errors inside a group."""
    record = {
        "run_id": run_id,
        "error_type": type(exc).__name__,
        "message": _redact_record(str(exc), secrets),
        "traceback": _redact_record("".join(traceback.format_exception(exc)), secrets),
        "observed_at": datetime.now(timezone.utc).isoformat(),
    }
    if getattr(exc, "exceptions", None) or isinstance(exc, TrialFailedError):
        record["sub_exceptions"] = [
            {"type": leaf["type"], "message": _redact_record(leaf["message"], secrets)}
            for leaf in _exception_leaves(exc)
        ]
    if isinstance(exc, TrialFailedError):
        # Harbor's reading of the exception its trial recorded, as for a cancellation.
        record["failure_cause"] = policy_for(exc.exception_type).cause.value
    return record


def _write_cancelled_record(
    run_dir: Path,
    *,
    task_id: str,
    model: str,
    written_by: str,
    exception: ExceptionInfo,
    trace_status: str,
    trace_capture_error_type: str | None = None,
    secrets: tuple[str, ...] | list[str],
) -> None:
    """The one writer of a cancelled launch's `launch_error.json`.

    Two routes reach a cancelled launch: the trial-ended hook that Harbor runs
    while it finalizes the cancelled trial (`trial_hook`), and the cancellation
    handler in `launch_task` when no trial ended (`launch_task`). Both write this
    record, so the caller reads one shape and `written_by` names the route.
    The exception's message and traceback can echo a command line or URL that
    holds the token, so `secrets` is required, as for the failure record.
    """
    _write_json(run_dir / "launch_error.json", {
        "run_id": run_dir.name,
        "task_id": task_id, "model": model,
        # Harbor's reading of the recorded exception: "cancelled" for a cancellation.
        "failure_cause": exception.policy.cause.value,
        "error_type": exception.exception_type,
        "exception_info": exception.model_dump(mode="json"),
        "trace_status": trace_status,
        "trace_capture_error_type": trace_capture_error_type,
        "written_by": written_by,
        "observed_at": datetime.now(timezone.utc).isoformat(),
    }, secrets=secrets)


def _primary_cause(
    exc: BaseException, secrets: tuple[str, ...] | list[str] = ()
) -> str | None:
    """Name the error inside a group, so the MCP caller sees the real failure."""
    if not (getattr(exc, "exceptions", None) or isinstance(exc, TrialFailedError)):
        return None
    leaves = _exception_leaves(exc)
    if not leaves:
        return None
    return f"{leaves[0]['type']}: {_redact_record(leaves[0]['message'], secrets)}"


def format_completed_launch(
    *, run_id: str, task_id: str, model: str, trial: TrialResult,
    artifacts: dict[str, str], missing_artifacts: list[str],
    verifier_output: str | None,
) -> dict:
    rewards = trial.verifier_result.rewards if trial.verifier_result else None
    reward = rewards.get("reward") if rewards else None
    # The record names what ran, read from the trial's own configuration.
    agent = AGENTS_BY_IMPORT_PATH[trial.config.agent.import_path]
    # How the trial ended, as Harbor reads the exceptions it recorded.
    cause = trial.failure_cause
    return {
        "run_id": run_id, "task_id": task_id,
        "agent": agent.name, "model": model, "verifier_reward": reward,
        # This server's label, not Harbor's: it reads the same recorded exceptions
        # that `failure_cause` reads (a multi-step trial records some on its steps).
        "outcome": "succeeded" if cause is None and reward == 1 else "failed",
        "failure_cause": None if cause is None else cause.value,
        "reward_valid": trial.reward_valid,
        "score_format": SCORE_FORMAT,
        "exception_info": (
            trial.exception_info.model_dump(mode="json")
            if trial.exception_info is not None else None
        ),
        # The verifier's console output, which Harbor keeps beside the reward.
        "verifier_output": verifier_output,
        "artifacts": artifacts, "missing_artifacts": missing_artifacts,
        # The Bedrock Runtime API through which this agent calls the model.
        "provider_route": agent.provider_route,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


def _require_agent_trace(trial: TrialResult, paths: TrialPaths) -> None:
    """Raise the trial's own exception when the agent left no trace behind.

    Harbor completes a trial whose environment failed to start, with that
    exception in the trial result and no agent directory. Retaining the trace
    would then fail on the missing file and hide the environment's own error
    behind that failure. A trial whose agent ran and
    failed has its trace, and stays a completed launch with `outcome: "failed"`.
    """
    info = trial.exception_info
    if info is not None and not (paths.agent_dir / "trajectory.json").is_file():
        raise TrialFailedError(info.exception_type, info.exception_message)


def _verifier_result(paths: TrialPaths, *, reward_valid: bool | None = None) -> dict[str, Any] | None:
    """The verifier result in the trial's own result file, or None when it holds none.

    Harbor writes the file before it runs the trial-ended hooks and before
    `Job.run` returns (`Trial._finalize`), so it is there whenever a trial is
    retained. The file is read like the other records beside the task's
    directories: a link is not followed.
    """
    try:
        with open(paths.result_path, "rb", opener=no_follow) as recorded:
            trial = TrialResult.model_validate_json(recorded.read())
    except OSError:
        return None
    if trial.verifier_result is None:
        return None
    verifier = trial.verifier_result.model_dump(mode="json")
    if reward_valid is not None:
        if reward_valid is not trial.reward_valid:
            raise ValueError("Launch reward_valid disagrees with the recorded trial")
        verifier["reward_valid"] = reward_valid
    return verifier


def read_task_verifier(run_dir: Path, *, include_reward_valid: bool = False) -> dict[str, Any] | None:
    """Replay the launch's score format without using score.json as evidence.

    Earlier launches can have a flag in launch.json but none in the report.
    For separate analysis only, include_reward_valid also joins those flags.
    """
    trials = [TrialPaths(path) for path in (run_dir / "harbor").glob("*") if path.is_dir()]
    if len(trials) != 1:
        return None
    try:
        with open(run_dir / "launch.json", "rb", opener=no_follow) as recorded:
            launch = strict_loads(recorded.read())
    except FileNotFoundError:  # Cancelled launches have only launch_error.json.
        return _verifier_result(trials[0])
    if not isinstance(launch, dict):
        raise ValueError("Expected a launch record")
    if "score_format" not in launch:
        if not include_reward_valid or "reward_valid" not in launch:
            return _verifier_result(trials[0])
    elif launch["score_format"] != SCORE_FORMAT:
        raise ValueError("Unknown score format")
    if launch.get("run_id") != run_dir.name or type(launch.get("reward_valid")) is not bool:
        raise ValueError("Expected this run's boolean launch reward_valid")
    result = _verifier_result(trials[0], reward_valid=launch["reward_valid"])
    if result is not None:
        reward = (result.get("rewards") or {}).get("reward")
        if type(launch.get("verifier_reward")) is bool or launch.get("verifier_reward") != reward:
            raise ValueError("Launch reward disagrees with the recorded trial")
    return result


def _retain_trace(
    paths: TrialPaths, run_dir: Path, *, secrets: tuple[str, ...] | list[str],
    reward_valid: bool | None = None,
) -> None:
    # The task container can write the agent directory: read a regular file only.
    with open(paths.agent_dir / "trajectory.json", "rb", opener=no_follow) as retained:
        trajectory = Trajectory.model_validate_json(retained.read())
    trace = trajectory.model_dump(mode="json")
    trace = _write_json(run_dir / "trajectory.json", trace, secrets=secrets)
    score = score_atif(
        trace, trace_id=run_dir.name, task_verifier=_verifier_result(paths, reward_valid=reward_valid),
    ).model_dump(mode="json")
    _write_json(run_dir / "score.json", score, secrets=secrets)
