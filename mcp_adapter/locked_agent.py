"""Harbor's Mini SWE-Agent with a hash-locked, preinstalled toolchain."""

import asyncio
import copy
import errno
import json
import os
import shlex
import shutil
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import anyio
from botocore import UNSIGNED
from botocore.config import Config
from botocore.exceptions import UnknownRegionError
from botocore.session import get_session
from harbor.agents.installed.claude_code import ClaudeCode
from harbor.agents.installed.mini_swe_agent import MiniSweAgent, MiniSweAgentOptions
from pydantic import BaseModel, ConfigDict, Field
from harbor.constants import MAIN_SERVICE_NAME
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.trajectories.trajectory import Trajectory
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from mcp_adapter.json_files import write_json_atomically

# The one place that names the releases the agent container installs.
AGENT_REQUIREMENTS = (
    Path(__file__).resolve().parents[1] / "runtimes" / "trace_testbed" / "requirements-agent.txt"
)
CHECKED_PACKAGES = ("mini-swe-agent", "litellm", "mcp")

# The one place that names the Claude Code and MCP server releases the MCP task
# image installs: npm ci installs exactly this lock and checks each package's
# integrity hash.
CLAUDE_CODE_AGENT = AGENT_REQUIREMENTS.parent / "claude-code-agent"
CLAUDE_CODE_PACKAGES = ("@anthropic-ai/claude-code", "@modelcontextprotocol/server-filesystem")

# The agent class the container CLI runs: it persists each call before its
# command runs and each result afterwards (mcp_adapter/durable_agent.py,
# installed into the toolchain below under this module name).
DURABLE_AGENT_CLASS = "rs_durable_agent.DurableInteractiveAgent"
# Where the module is uploaded before the root step puts it in place.
DURABLE_AGENT_UPLOAD = "/tmp/rs_durable_agent.py"


def locked_version(package: str) -> str:
    """The release of `package` pinned in the hash-locked agent requirements."""
    wanted = canonicalize_name(package)
    for line in AGENT_REQUIREMENTS.read_text().splitlines():
        # A pin starts in column 0; hashes and "# via" comments are indented.
        if not line or line[0] in " #-":
            continue
        requirement = Requirement(line.removesuffix("\\").strip())
        if canonicalize_name(requirement.name) == wanted:
            (pin,) = requirement.specifier
            return pin.version
    raise LookupError(f"{package} is not pinned in {AGENT_REQUIREMENTS}")


def locked_npm_version(package: str, *, agent_dir: Path | None = None) -> str:
    """The release of `package` in the MCP task image's npm lock."""
    directory = CLAUDE_CODE_AGENT if agent_dir is None else agent_dir
    lock = json.loads((directory / "package-lock.json").read_text())
    entry = lock["packages"].get(f"node_modules/{package}")
    if entry is None:
        raise LookupError(f"{package} is not locked in {directory}")
    return entry["version"]


def bedrock_runtime_host(region: str) -> str | None:
    """The host of the Bedrock Runtime endpoint in `region`, or None when `region` is
    not a well-formed region name. Botocore builds the host from the name, so a
    well-formed name that AWS does not offer (`us-east-9`) also gets a host. It is the
    host of a client built for that region; the client is unsigned, so it looks up no
    credentials and makes no network call. It ignores endpoint overrides and FIPS or
    dual-stack settings in the environment: the agent may reach only the AWS host of
    the region."""
    session = get_session()
    try:
        session.get_partition_for_region(region)
    except UnknownRegionError:
        return None
    client = session.create_client(
        "bedrock-runtime",
        region_name=region,
        config=Config(
            signature_version=UNSIGNED,
            ignore_configured_endpoint_urls=True,
            use_fips_endpoint=False,
            use_dualstack_endpoint=False,
        ),
    )
    return urlparse(client.meta.endpoint_url).hostname


# The program the network guard runs in the agent container. Harbor has already
# applied the agent phase's allowlist by then. A TCP connect alone can reach its
# transparent proxy, so the probe requires denial after sending a harmless HEAD
# request, without reading a body.
IMDS_PROBE = r"""
import errno
import json
import socket
import ssl
import sys

host = sys.argv[1]
# Bound each observation while allowing Harbor's five-second protocol sniff.
with socket.create_connection((host, 443), timeout=10) as connection:
    with ssl.create_default_context().wrap_socket(connection, server_hostname=host):
        pass
try:
    with socket.create_connection(("169.254.169.254", 80), timeout=10) as connection:
        connection.sendall(
            b"HEAD / HTTP/1.1\r\nHost: 169.254.169.254\r\nConnection: close\r\n\r\n"
        )
        response = connection.recv(1)
        if response:
            raise RuntimeError("IMDS returned data through the agent network policy")
        denial = "eof"
except (ConnectionResetError, ConnectionRefusedError):
    denial = "connection_rejected"
except TimeoutError:
    denial = "timeout"
except OSError as error:
    if error.errno not in {errno.ENETUNREACH, errno.EHOSTUNREACH}:
        raise
    denial = "unreachable"
print(json.dumps({
    "status": "passed",
    "positive_control": "bedrock_tls_handshake_passed",
    "imds_http": "denied",
    "denial_observed": denial,
}))
"""


class GuardProbeResult(BaseModel):
    """The one object IMDS_PROBE prints when both observations passed.

    A probe that exits 0 has not thereby passed: it must also say so, with each
    observation it was written to make.
    """

    model_config = ConfigDict(extra="forbid")
    status: Literal["passed"]
    positive_control: Literal["bedrock_tls_handshake_passed"]
    imds_http: Literal["denied"]
    denial_observed: Literal["eof", "connection_rejected", "timeout", "unreachable"]


async def run_network_guard(agent, environment: BaseEnvironment, python: str) -> None:
    """Check the agent phase's network policy before the agent starts.

    `python` is an interpreter inside the agent container. Every locked agent
    runs this one probe and keeps its record, imds-guard.json, in its logs.
    """
    record = {
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "status": "failed",
        "imds_address": "169.254.169.254",
        "positive_control": "unverified",
        "imds_http": "unverified",
    }
    try:
        host = bedrock_runtime_host(agent.extra_env["AWS_REGION"])
        if not host:
            raise RuntimeError("Bedrock endpoint metadata is unavailable")
        record["bedrock_host"] = host
        result = await agent.exec_as_agent(
            environment,
            command=python + " -c "
            + shlex.quote(IMDS_PROBE) + " " + shlex.quote(host),
            # Two bounded socket observations plus container exec overhead.
            timeout_sec=30,
        )
        record.update(GuardProbeResult.model_validate_json(result.stdout).model_dump())
    except Exception as exc:
        record["error_type"] = type(exc).__name__
        raise
    finally:
        agent.logs_dir.mkdir(parents=True, exist_ok=True)
        write_json_atomically(agent.logs_dir / "imds-guard.json", record)


async def _run_with_cancelled_service_cleanup(run, environment: BaseEnvironment) -> None:
    try:
        await run
    except asyncio.CancelledError as cancelled:
        # Cancelling compose exec leaves its container process alive. Stop the
        # service before Harbor converts the mounted native trajectory. If the
        # stop fails, the run was still cancelled: the note records that the
        # agent process may have kept writing.
        with anyio.CancelScope(shield=True):
            try:
                await environment.stop_service(MAIN_SERVICE_NAME)
            except Exception as exc:
                cancelled.add_note(
                    f"Stopping the agent service after cancellation failed: "
                    f"{type(exc).__name__}: {exc}")
        raise


# The files Harbor's converters write into the agent logs after a run.
CONVERTED_FILES = ("trajectory.json", "trajectory.harbor.json")
_NO_FOLLOW = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def _copy_without_following_links(directory: int, destination: Path) -> None:
    """Copy the regular files and directories of an open directory into `destination`.

    Each entry is opened relative to its parent's descriptor with `O_NOFOLLOW`, so
    an entry that is swapped for a link after the listing is refused, not followed.
    A link, a pipe or a device raises OSError.
    """
    destination.mkdir()
    with os.scandir(directory) as entries:
        names = sorted(entry.name for entry in entries)
    for name in names:
        descriptor = os.open(name, _NO_FOLLOW, dir_fd=directory)
        try:
            mode = os.fstat(descriptor).st_mode
            if stat.S_ISDIR(mode):
                _copy_without_following_links(descriptor, destination / name)
            elif stat.S_ISREG(mode):
                with os.fdopen(os.dup(descriptor), "rb") as source, (destination / name).open("xb") as copy_:
                    shutil.copyfileobj(source, copy_)
            else:
                raise OSError(errno.EINVAL, "neither a regular file nor a directory", name)
        finally:
            os.close(descriptor)


def convert_in_host_staging(agent, context: AgentContext) -> None:
    """Run the agent's post-run conversion on a host-owned copy of its logs.

    The task container can write the logs directory while the host converts, so
    a link left at a name Harbor's converter reads or writes would make the host
    read or overwrite a file outside the trial. The converter instead sees a
    copy that the host made without following links (a link in the logs raises
    OSError), and each file it writes is published into the logs by renaming a
    new file over the name: a hardlink's other names keep their content. Converted
    names are removed from the staging copy first, so a file the agent left cannot
    stand in for a converter that produced no trajectory. With no native record
    and no agent-left output, the hook returns as Harbor's own hook does.
    """
    with tempfile.TemporaryDirectory(prefix="post-run-") as name:
        staging = Path(name) / "agent"
        logs = os.open(agent.logs_dir, _NO_FOLLOW | os.O_DIRECTORY)
        try:
            _copy_without_following_links(logs, staging)
        finally:
            os.close(logs)
        staged = copy.copy(agent)
        staged.logs_dir = staging
        agent_left_output = any((staging / converted).is_file() for converted in CONVERTED_FILES)
        has_native_record = (
            (staging / "mini-swe-agent.trajectory.json").is_file()
            or any((staging / "sessions").rglob("*.jsonl"))
        )
        for converted in CONVERTED_FILES:
            (staging / converted).unlink(missing_ok=True)
        staged.convert_native_record(context)
        if ((agent_left_output or has_native_record)
                and not any((staging / converted).is_file() for converted in CONVERTED_FILES)):
            raise RuntimeError("agent conversion produced no trajectory")
        for converted in CONVERTED_FILES:
            if (staging / converted).is_file():
                with tempfile.NamedTemporaryFile(
                    dir=agent.logs_dir, prefix=f".{converted}.", delete=False
                ) as published:
                    published.write((staging / converted).read_bytes())
                shutil.copymode(staging / converted, published.name)
                os.replace(published.name, agent.logs_dir / converted)


class LockedMiniSweAgentOptions(MiniSweAgentOptions):
    durable_module: str | None = Field(
        default=None,
        description="The run's snapshot of durable_agent.py; install uploads these bytes, "
                    "which the run's source identity records.")


class LockedMiniSweAgent(MiniSweAgent):
    options_model = LockedMiniSweAgentOptions

    def get_version_command(self) -> str:
        return "/opt/mini-swe-agent/bin/python -c " + shlex.quote(
            "from importlib.metadata import version; print(version('mini-swe-agent'))"
        )

    async def install(self, environment: BaseEnvironment) -> None:
        check = (
            "from importlib.metadata import version; "
            + "".join(
                f"assert version({name!r}) == {locked_version(name)!r}, {name!r}; "
                for name in CHECKED_PACKAGES
            )
            + "import mcp; "
            "import minisweagent.models.litellm_model; "
            "print('Locked Mini SWE-Agent, LiteLLM model module and MCP verified')"
        )
        await self.exec_as_agent(
            environment,
            command=(
                "/opt/mini-swe-agent/bin/python -c " + shlex.quote(check)
                + " && mini-swe-agent --help"
            ),
        )
        if self.options.durable_module is None:
            raise RuntimeError(
                "Installing the durable agent needs the run's snapshot of durable_agent.py")
        await environment.upload_file(Path(self.options.durable_module), DURABLE_AGENT_UPLOAD)
        # The toolchain under /opt/mini-swe-agent stays root-owned; installing
        # a module into its site-packages is a system-level write (upstream's
        # installed-agent contract: exec_as_root for system installs), while
        # the import below stays a user-level check because the container CLI
        # runs as the task user.
        await self.exec_as_root(
            environment,
            command=(
                'SP="$(/opt/mini-swe-agent/bin/python -c '
                "'import site; print(site.getsitepackages()[0])')\" "
                f'&& install -m 0644 {DURABLE_AGENT_UPLOAD} "$SP/rs_durable_agent.py"'
            ),
        )
        await self.exec_as_agent(
            environment,
            command=(
                "/opt/mini-swe-agent/bin/python -c "
                "'from rs_durable_agent import DurableInteractiveAgent; "
                "print(DurableInteractiveAgent.__name__)'"
            ),
        )

    def build_cli_flags(self) -> str:
        return super().build_cli_flags() + f" --agent-class={DURABLE_AGENT_CLASS}"

    def populate_context_post_run(self, context: AgentContext) -> None:
        convert_in_host_staging(self, context)

    def convert_native_record(self, context: AgentContext) -> None:
        """Harbor's conversion, then the native tool-call IDs it drops (staged logs)."""
        super().populate_context_post_run(context)
        atif_path = self.logs_dir / "trajectory.json"
        if not atif_path.is_file():
            if (self.logs_dir / "mini-swe-agent.trajectory.json").exists():
                raise RuntimeError("Harbor wrote no ATIF trajectory from the native record")
            return
        original = atif_path.read_bytes()
        (self.logs_dir / "trajectory.harbor.json").write_bytes(original)
        trajectory = Trajectory.model_validate_json(original)
        native = json.loads(
            (self.logs_dir / "mini-swe-agent.trajectory.json").read_text()
        )

        # STOPGAP: Harbor 0.25.0 drops source_call_id on role="tool" messages.
        # Upstream pull request: harbor-framework/harbor#3981
        # (https://github.com/harbor-framework/harbor/pull/3981).
        # Removal condition: when the pinned Harbor release includes that fix.
        # Until then, keep stock conversion and restore only native IDs after
        # validating complete call groups and their observation sequence.
        groups = []
        current = None
        for message in native["messages"]:
            role = message.get("role")
            if role == "assistant":
                current = None
                if message.get("tool_calls"):
                    current = (message["tool_calls"], [])
                    groups.append(current)
            elif role == "system":
                current = None
            elif current is not None and role in {"tool", "user"}:
                current[1].append(message)

        steps = [step for step in trajectory.steps if step.tool_calls]
        if len(groups) != len(steps):
            raise RuntimeError("Native and ATIF tool-call group counts differ")
        restorations = []
        for (calls, observations), step in zip(groups, steps, strict=True):
            ids = [call.get("id") for call in calls]
            if any(not isinstance(value, str) or not value for value in ids):
                raise RuntimeError("Native tool-call identifiers are missing")
            if len(set(ids)) != len(ids):
                raise RuntimeError("Native tool-call group has ambiguous identifiers")
            if ids != [call.tool_call_id for call in step.tool_calls]:
                raise RuntimeError("Native and ATIF tool-call identifiers differ")
            for native_call, call in zip(calls, step.tool_calls, strict=True):
                function = native_call["function"]
                arguments = function["arguments"]
                if isinstance(arguments, str):
                    arguments = json.loads(arguments)
                if function["name"] != call.function_name or arguments != call.arguments:
                    raise RuntimeError("Native and ATIF tool-call contents differ")
            results = step.observation.results if step.observation else []
            if len(observations) != len(results):
                raise RuntimeError("Native and ATIF observation counts differ")
            observed_ids = set()
            for message, result in zip(observations, results, strict=True):
                if message.get("content") != result.content:
                    raise RuntimeError("Native and ATIF observation contents differ")
                source_id = message.get("tool_call_id") if message["role"] == "tool" else None
                if message["role"] == "tool" and source_id not in ids:
                    raise RuntimeError("Native observation references an unknown tool call")
                if result.source_call_id is not None and result.source_call_id != source_id:
                    raise RuntimeError("Native and ATIF observation identifiers contradict")
                if source_id is not None:
                    if source_id in observed_ids:
                        raise RuntimeError("Native tool call has duplicate observation results")
                    observed_ids.add(source_id)
                    restorations.append((result, source_id))
        for result, source_id in restorations:
            result.source_call_id = source_id
        trajectory = Trajectory.model_validate(trajectory.model_dump(mode="json"))
        atif_path.write_text(json.dumps(trajectory.to_json_dict(), indent=2) + "\n")

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        await run_network_guard(self, environment, "/opt/mini-swe-agent/bin/python")
        await _run_with_cancelled_service_cleanup(
            super().run(instruction=instruction, environment=environment, context=context),
            environment,
        )


class LockedClaudeCode(ClaudeCode):
    """Harbor's Claude Code, the native MCP client of the MCP tasks.

    The MCP task image carries Claude Code and the MCP server from the npm
    lock; a no-network task cannot download them, so install() checks the
    locked releases in the container and installs nothing.
    """

    def populate_context_post_run(self, context: AgentContext) -> None:
        convert_in_host_staging(self, context)

    def convert_native_record(self, context: AgentContext) -> None:
        super().populate_context_post_run(context)

    async def install(self, environment: BaseEnvironment) -> None:
        expected = {name: locked_npm_version(name) for name in CLAUDE_CODE_PACKAGES}
        check = (
            "const expected = JSON.parse(process.argv[1]);"
            "for (const [name, version] of Object.entries(expected)) {"
            "  const found = require(`/opt/claude-code-agent/node_modules/${name}/package.json`).version;"
            "  if (found !== version) {"
            "    console.error(`${name} ${found} is not the locked ${version}`); process.exit(1); }"
            "}"
            "console.log('Locked Claude Code and MCP server verified');"
        )
        await self.exec_as_agent(
            environment,
            command="node -e " + shlex.quote(check) + " " + shlex.quote(json.dumps(expected))
            + " && claude --version",
        )

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        # The MCP task image is the official Python image with Claude Code added.
        await run_network_guard(self, environment, "/usr/local/bin/python3")
        await _run_with_cancelled_service_cleanup(
            super().run(instruction=instruction, environment=environment, context=context),
            environment,
        )
