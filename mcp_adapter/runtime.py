"""Task catalogue admission and the complete Harbor run lifecycle."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path
import re
from uuid import uuid4

from harbor.agents.agent_auth_resolution import resolve_agent_model_connection
from harbor.job import Job
from harbor.models.job.config import JobConfig
from harbor.models.task.config import NetworkMode, VerifierEnvironmentMode
from harbor.models.task.task import Task
from harbor.models.task.verifier_mode import resolve_task_verifier_mode
from harbor.models.trial.config import AgentConfig, EnvironmentConfig, TaskConfig, VerifierConfig
from harbor.models.trial.error_policy import FailureCause
from harbor.models.trial.paths import TrialPaths
from harbor.models.trial.result import ExceptionInfo
from harbor.models.trajectories import Trajectory
from harbor.trial.hooks import TrialHookEvent
from harbor.trial.network_policy import resolve_trial_network_plan
from mcp.server.mcpserver.exceptions import ToolError

from mcp_adapter.errors import (
    PreflightFailedError,
    RunNotFoundError,
    RunPendingError,
    UnknownTaskError,
)
from mcp_adapter.image_identity import _register_image_hook
from mcp_adapter.locked_agent import AGENT_REQUIREMENTS, CLAUDE_CODE_AGENT, bedrock_runtime_host
from mcp_adapter.model_policy import validate_live_model
from mcp_adapter.run_evidence import (
    no_follow,
    _launch_error_record,
    _primary_cause,
    _require_agent_trace,
    _retain_trace,
    _scrub_job_files,
    _write_cancelled_record,
    _write_json,
    format_completed_launch,
    read_task_verifier,
)
from mcp_adapter.source_snapshot import _snapshot_source, implementation_digests
from mcp_adapter.task_agents import CLAUDE_CODE, MINI_SWE_AGENT, declared_frame, set_frame, task_agent
from mcp_adapter.trace_report import score_trace as score_atif
from mcp_adapter.token_shape import BEDROCK_BEARER


RUN_ID = re.compile(r"mcp-[0-9a-f]{32}\Z")


def _admit_task(path: Path, agent_requirements: bytes) -> Task:
    """Load a task and refuse it unless the testbed can run it as declared."""
    task = Task(path)
    if not task.instruction.strip():
        raise PreflightFailedError(f"Task {path.name!r} instruction is empty")
    try:
        declared_frame(task.config)
    except ValueError as error:
        raise PreflightFailedError(f"Task {path.name!r}: {error}") from None
    if task_agent(task.config) is CLAUDE_CODE:
        # The image installs Claude Code and the MCP server with npm ci
        # from these files, so they must be the canonical lock.
        if any(
            not (path / "environment" / "claude-code-agent" / name).is_file()
            or (path / "environment" / "claude-code-agent" / name).read_bytes()
            != (CLAUDE_CODE_AGENT / name).read_bytes()
            for name in ("package.json", "package-lock.json")
        ):
            raise PreflightFailedError(
                f"Unsupported task runtime for {path.name!r}: an MCP task requires "
                "the canonical locked Claude Code toolchain "
                "(runtimes/trace_testbed/claude-code-agent)"
            )
    else:
        task_requirements = path / "environment" / "requirements-agent.txt"
        if (
            not task_requirements.is_file()
            or task_requirements.read_bytes() != agent_requirements
        ):
            raise PreflightFailedError(
                f"Unsupported task runtime for {path.name!r}: requires the canonical "
                "hash-locked Mini SWE-Agent requirements"
            )
    # Harbor's own resolution of the task's phases, as a trial applies it: the
    # agent, its environment, the verifier and the verifier's environment each
    # get a policy, and any of them can widen the top-level `no-network`.
    mode = resolve_task_verifier_mode(task.config)
    if mode is not VerifierEnvironmentMode.SEPARATE:
        raise PreflightFailedError(f"Task {path.name} must use a separate verifier")
    plan = resolve_trial_network_plan(
        task.config, AgentConfig(), EnvironmentConfig(), VerifierConfig(),
        None, verifier_mode=mode)
    phases = (plan.agent_env_baseline, plan.agent_phase,
              plan.verifier_env_baseline, plan.verifier_phase)
    if any(policy is None or policy.network_mode is not NetworkMode.NO_NETWORK
           for policy in phases):
        raise PreflightFailedError(f"Task {path.name} must declare no-network in every phase")
    if not all(isinstance(source, str) for source in task.config.artifacts):
        raise PreflightFailedError(
            f"Task {path.name} artifacts must be plain container paths"
        )
    return task


def _read_artifact(copy: Path, source: str) -> dict[str, str]:
    """What the launch result says about one declared artifact, by its path in the container.

    A file gives its text. A folder gives the list of its files, one on each line, and the
    text of each file, so that an empty folder is told apart from one that is missing. The
    task container writes the artifacts directory: a link in it is not an artifact, and is
    never read through.
    """
    def text(path: Path) -> str:
        with open(path, "rb", opener=no_follow) as produced:
            return produced.read().decode(errors="replace")

    if copy.is_symlink() or not copy.is_dir():
        return {source: text(copy)}
    names = sorted(path.relative_to(copy).as_posix() for path in copy.rglob("*")
                   if path.is_file() and not path.is_symlink())
    return {source: "".join(name + "\n" for name in names),
            **{f"{source}/{name}": text(copy / name) for name in names}}


@dataclass(frozen=True)
class Runtime:
    tasks: dict[str, Task]
    runs_root: Path
    cost_limit: float
    step_limit: int | None = None
    # Each implementation file's SHA-256 when the server started, by path.
    implementation: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_env(cls) -> Runtime:
        required = ("RS_MCP_TASKS_PARENT", "RS_MCP_RUNS_ROOT", "RS_MCP_COST_LIMIT_USD")
        missing = [name for name in required if not os.environ.get(name)]
        if missing:
            raise PreflightFailedError(f"Missing required configuration: {', '.join(missing)}")
        parent = Path(os.environ["RS_MCP_TASKS_PARENT"]).resolve(strict=True)
        runs_root = Path(os.environ["RS_MCP_RUNS_ROOT"]).resolve()
        cost_limit = float(os.environ["RS_MCP_COST_LIMIT_USD"])
        if not math.isfinite(cost_limit) or cost_limit <= 0:
            raise PreflightFailedError("RS_MCP_COST_LIMIT_USD must be finite and positive")
        step_limit = None
        if "RS_MCP_STEP_LIMIT" in os.environ:
            # Optional: unset means the agent makes as many model calls as it needs.
            text = os.environ["RS_MCP_STEP_LIMIT"]
            if not (text.isascii() and text.isdigit() and int(text) > 0):
                raise PreflightFailedError(
                    "RS_MCP_STEP_LIMIT must be a positive whole number of model calls"
                )
            step_limit = int(text)
        if not parent.is_dir():
            raise PreflightFailedError("RS_MCP_TASKS_PARENT must be a task directory")
        if runs_root == parent or runs_root.is_relative_to(parent):
            raise PreflightFailedError("The runs directory must be outside the task catalogue")
        agent_requirements = AGENT_REQUIREMENTS.read_bytes()
        tasks = {}
        for path in sorted(parent.iterdir()):
            if not path.is_dir() or not (path / "task.toml").is_file():
                continue
            if path.is_symlink():
                raise PreflightFailedError("Task catalogue entries must not be symlinks")
            tasks[path.name] = _admit_task(path, agent_requirements)
        if not tasks:
            raise PreflightFailedError("The task catalogue contains no valid tasks")
        return cls(tasks=tasks, runs_root=runs_root, cost_limit=cost_limit,
                   step_limit=step_limit, implementation=implementation_digests())

    def list_tasks(self) -> dict:
        return {"tasks": [
            {"task_id": name, "description": task.instruction.splitlines()[0],
             "agent": task_agent(task.config).name}
            for name, task in self.tasks.items()
        ]}

    def recorded_run(self, run_id: str) -> Path:
        if not RUN_ID.fullmatch(run_id):
            raise RunNotFoundError("Unknown run identifier")
        path = self.runs_root / run_id
        if path.is_symlink() or not path.is_dir():
            raise RunNotFoundError(f"Unknown recorded run {run_id}")
        if not any(
            (path / record).is_file() for record in ("launch.json", "launch_error.json")
        ):
            # `launch_task` creates the run directory before it starts Harbor and
            # writes the outcome record last, so a directory with no outcome is a
            # launch in progress - or one whose server stopped before it could
            # record how it ended. Either way the identifier is known.
            raise RunPendingError(
                f"Run {run_id} was launched and has not finished, or the server "
                "stopped before it recorded how the launch ended: no outcome is "
                "recorded, so there is no trace to return. Ask again when the "
                "launch has returned or been cancelled."
            )
        return path

    def get_trace(self, run_id: str) -> dict:
        try:
            with open(self.recorded_run(run_id) / "trajectory.json", "rb", opener=no_follow) as retained:
                trace = retained.read()
        except OSError:
            # Absent, or a link: a link is never followed to another file.
            raise ToolError(f"Trace unavailable for this run {run_id}") from None
        return Trajectory.model_validate_json(trace).model_dump(mode="json")

    def score_trace(self, run_id: str) -> dict:
        run_dir = self.recorded_run(run_id)
        trace = self.get_trace(run_id)
        return score_atif(
            trace, trace_id=run_id, task_verifier=read_task_verifier(run_dir),
        ).model_dump(mode="json")

    async def launch_task(
        self, task_id: str, model: str, run_id: str | None = None, *, effort: str | None = None
    ) -> dict:
        if task_id not in self.tasks:
            raise UnknownTaskError(f"Unknown task {task_id!r}")
        runs = task_agent(self.tasks[task_id].config)
        if not runs.names_route(model):
            raise ValueError(runs.refusal)
        validate_live_model(model)
        if run_id is None:
            run_id = "mcp-" + uuid4().hex
        elif not RUN_ID.fullmatch(run_id):
            raise ValueError(
                "run_id must have the form mcp- followed by 32 hex characters"
            )
        for name in ("AWS_BEARER_TOKEN_BEDROCK", "AWS_REGION", "AWS_DEFAULT_REGION"):
            if not os.environ.get(name):
                raise PreflightFailedError(f"Required Bedrock authentication variable {name} is unset")
        token = os.environ["AWS_BEARER_TOKEN_BEDROCK"]
        # Harbor's native file scrub cannot preserve escaped secrets or numeric
        # JSON fields that match a numeric token. Reject those shapes before any
        # run is allocated; classify numbers without converting large integers.
        try:
            parsed = json.loads(token, parse_int=lambda _: 0, parse_float=lambda _: 0)
        except json.JSONDecodeError:
            parsed = None
        if type(parsed) in (int, float):
            raise PreflightFailedError(
                "AWS_BEARER_TOKEN_BEDROCK must not be a JSON number; set it to "
                "the unchanged output of aws-bedrock-token-generator"
            )
        if not BEDROCK_BEARER.fullmatch(token):
            raise PreflightFailedError(
                "AWS_BEARER_TOKEN_BEDROCK contains unsupported characters; set it "
                "to the unchanged output of aws-bedrock-token-generator "
                "(letters, digits, +, /, = and - only)"
            )
        # Every record this launch writes is scrubbed of the token: a message can
        # echo a command line or URL that holds it.
        secrets = [token]
        host = bedrock_runtime_host(os.environ["AWS_REGION"])
        if not host:
            raise PreflightFailedError(
                "AWS_REGION is not a well-formed region name, so Botocore has no "
                "Bedrock Runtime endpoint for it"
            )
        agent = runs.build(model, host, self.cost_limit, self.step_limit, effort)
        connection = resolve_agent_model_connection(agent)
        if connection.user_supplied_base_url is not None:
            raise PreflightFailedError("Inference endpoint overrides are not supported")
        if connection.provider != runs.provider:
            raise PreflightFailedError("The resolved model provider must be Amazon Bedrock")

        run_dir = self.runs_root / run_id
        try:
            # Creating the folder claims the id: of launches that receive one id at
            # once, only one creates it.
            run_dir.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            raise ValueError(f"run id {run_id} is already recorded") from None
        try:
            task_dir = _snapshot_source(self.tasks[task_id], run_dir)
            snapshot = json.loads((run_dir / "source_identity.json").read_text())["sha256"]
            if {name.removeprefix("implementation/"): sha for name, sha in snapshot.items()
                    if name.startswith("implementation/")} != self.implementation:
                raise PreflightFailedError(
                    "The implementation files on disk changed after the server started; "
                    "restart the server before launching")
            # The copied files are what Harbor runs: check them, not the startup copy.
            task = _admit_task(task_dir, AGENT_REQUIREMENTS.read_bytes())
            if task_agent(task.config) is not runs:
                raise PreflightFailedError(
                    f"Task {task_id!r} now selects another agent; restart the server")
            if runs is MINI_SWE_AGENT:
                own_files = run_dir / "source" / "implementation" / "mcp_adapter"
                agent.kwargs["durable_module"] = str(own_files / "durable_agent.py")
                if frame := declared_frame(task.config):
                    set_frame(agent, own_files / frame)
            config = JobConfig(
                job_name="harbor", jobs_dir=run_dir,
                n_concurrent_trials=1, quiet=True, agents=[agent],
                tasks=[TaskConfig(path=task_dir)],
                # Harbor-owned live log mounts expose native per-step evidence.
                environment=EnvironmentConfig(
                    type="docker", kwargs={"auto_mounting": True}
                ),
            )
            job = await Job.create(config)

            async def retain_cancelled_trial(event: TrialHookEvent) -> None:
                exception = event.result.exception_info
                if exception is None or exception.policy.cause is not FailureCause.CANCELLED:
                    return
                trace_status, capture_error = "unavailable", None
                try:
                    _retain_trace(
                        TrialPaths(job.job_dir / event.trial_name), run_dir,
                        secrets=secrets,
                    )
                    trace_status = "retained"
                except Exception as exc:
                    capture_error = type(exc).__name__
                    raise
                finally:
                    _write_cancelled_record(
                        run_dir, task_id=task_id, model=model,
                        written_by="trial_hook", exception=exception,
                        trace_status=trace_status,
                        trace_capture_error_type=capture_error,
                        secrets=secrets,
                    )

            job.on_trial_ended(retain_cancelled_trial)

            _register_image_hook(job, run_dir, secrets=secrets)
            try:
                result = await job.run()
            finally:
                _scrub_job_files(job.job_dir, secrets)
            if len(result.trial_results) != 1:
                raise RuntimeError("Harbor did not return exactly one trial")
            trial = result.trial_results[0]
            paths = TrialPaths(job.job_dir / trial.trial_name)
            _require_agent_trace(trial, paths)
            _retain_trace(paths, run_dir, secrets=secrets, reward_valid=trial.reward_valid)
            artifacts = {}
            missing_artifacts = []
            for source in task.config.artifacts:
                try:
                    artifacts.update(_read_artifact(paths.host_artifact_path("main", source), source))
                except OSError:
                    missing_artifacts.append(source)
            verifier_output = (
                paths.test_stdout_path.read_text(errors="replace")
                if paths.test_stdout_path.is_file() else None
            )
            launch = format_completed_launch(
                run_id=run_id, task_id=task_id, model=model, trial=trial,
                artifacts=artifacts, missing_artifacts=missing_artifacts,
                verifier_output=verifier_output,
            )
            return _write_json(run_dir / "launch.json", launch, secrets=secrets)
        except asyncio.CancelledError as exc:
            if not (run_dir / "launch_error.json").is_file():
                _write_cancelled_record(
                    run_dir, task_id=task_id, model=model, written_by="launch_task",
                    exception=ExceptionInfo.from_exception(exc),
                    trace_status="unavailable", secrets=secrets,
                )
            raise
        except Exception as exc:
            if not (run_dir / "launch_error.json").is_file():
                # The message can echo a command line or URL that holds the token.
                _write_json(
                    run_dir / "launch_error.json",
                    _launch_error_record(run_id, exc, secrets=secrets),
                    secrets=secrets,
                )
            cause = _primary_cause(exc, secrets=secrets)
            raise ToolError(
                f"Harbor launch {run_id} failed with {type(exc).__name__}"
                + (f" ({cause})" if cause else "")
                + "; the run directory retains the source and available Harbor evidence"
            ) from None
