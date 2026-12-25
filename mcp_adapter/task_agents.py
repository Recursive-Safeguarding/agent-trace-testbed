"""Task agent selection and locked configurations."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from harbor.models.task.config import TaskConfig as HarborTaskConfig
from harbor.models.trial.config import AgentConfig
import yaml

from mcp_adapter.locked_agent import locked_npm_version, locked_version


CONVERSE_ROUTE = "bedrock/converse/"
INVOKE_ROUTE = "bedrock/"
CLAUDE_SUBAGENT_MODEL_KEYS = (
    "ANTHROPIC_DEFAULT_SONNET_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL",
)


# The route is the Bedrock API an agent calls, named by the prefix of the model
# name: that is this adapter's policy. What follows the prefix is the provider's
# model identifier, an inference-profile ARN among them, and goes to Harbor as
# given (`mcp_adapter.runtime.resolve_agent_model_connection`); the provider decides what it names.
def _names_route(model: str, prefix: str) -> bool:
    payload = model[len(prefix):]
    return model.startswith(prefix) and bool(payload) and payload == payload.strip()


def converse_route(model: str) -> bool:
    return _names_route(model, CONVERSE_ROUTE)


def invoke_route(model: str) -> bool:
    return _names_route(model, INVOKE_ROUTE) and not model.startswith(CONVERSE_ROUTE)


def capture_effort_fields(agent: str, effort: str | None) -> tuple[dict[str, str], dict[str, str]]:
    """Harbor kwargs and environment overrides that carry a planned effort."""
    if effort is None:
        return {}, {}
    if agent == "mini-swe-agent":
        return {"reasoning_effort": effort}, {}
    if agent == "claude-code":
        return {}, {"CLAUDE_CODE_EFFORT_LEVEL": effort}
    raise ValueError(f"Unsupported agent for reasoning effort: {agent}")


def agent_config(
    model: str, bedrock_host: str, cost_limit: float, step_limit: int | None = None,
    effort: str | None = None,
) -> AgentConfig:
    kwargs: dict[str, Any] = {
        "version": locked_version("mini-swe-agent"), "cost_limit": str(cost_limit),
    }
    if step_limit is not None:
        # mini-swe-agent's own limit: after this many model calls its next query
        # raises LimitsExceeded, which the run loop records as the exit status.
        # Harbor's Mini SWE-Agent takes native configuration inline.
        kwargs["config"] = {"agent": {"step_limit": step_limit}}
    effort_kwargs, _ = capture_effort_fields("mini-swe-agent", effort)
    kwargs.update(effort_kwargs)
    return AgentConfig(
        import_path="mcp_adapter.locked_agent:LockedMiniSweAgent",
        model_name=model,
        extra_allowed_hosts=[bedrock_host],
        kwargs=kwargs,
        env={name: "${" + name + "}" for name in (
            "AWS_BEARER_TOKEN_BEDROCK", "AWS_REGION", "AWS_DEFAULT_REGION"
        )},
    )


def claude_code_agent_config(
    model: str, bedrock_host: str, cost_limit: float, step_limit: int | None = None,
    effort: str | None = None,
) -> AgentConfig:
    """Harbor's Claude Code on Bedrock, the native MCP client of the MCP tasks.

    Harbor registers the task's MCP servers with Claude Code and, for a
    bedrock/ model, runs it in Claude Code's documented Bedrock mode with the
    bearer token. Pin the small-model alias for background requests and the
    subagent overrides to the launched model. Claude Code stops itself at
    the run's cost limit, as Mini does at its own.
    """
    kwargs: dict[str, Any] = {
        "version": locked_npm_version("@anthropic-ai/claude-code"),
        "max_budget_usd": str(cost_limit),
    }
    if step_limit is not None:
        kwargs["max_turns"] = step_limit
    _, effort_env = capture_effort_fields("claude-code", effort)
    profile = model.removeprefix(INVOKE_ROUTE)
    return AgentConfig(
        import_path="mcp_adapter.locked_agent:LockedClaudeCode",
        model_name=model,
        extra_allowed_hosts=[bedrock_host],
        kwargs=kwargs,
        env={
            **{name: "${" + name + "}" for name in (
                "AWS_BEARER_TOKEN_BEDROCK", "AWS_REGION", "AWS_DEFAULT_REGION"
            )},
            "ANTHROPIC_DEFAULT_HAIKU_MODEL": profile,
            **dict.fromkeys(CLAUDE_SUBAGENT_MODEL_KEYS, profile),
            **effort_env,
        },
    )


# What a task can declare as `frame` under [metadata] in its task.toml, and the file with the text that mini-swe-agent
# then puts around the task in place of its default, which is written for repairing programs.
FRAMES = {"task-only": "task_only_frame.yaml"}


def declared_frame(config: HarborTaskConfig) -> str | None:
    """The file of the frame that the task declares; None if it declares none."""
    if "frame" not in config.metadata:
        return None
    frame = config.metadata["frame"]
    if not isinstance(frame, str) or frame not in FRAMES:
        raise ValueError(f"frame {frame!r} is none of {', '.join(FRAMES)}")
    return FRAMES[frame]


def set_frame(agent: AgentConfig, file: Path) -> None:
    """Give mini-swe-agent this configuration file, joined with a native configuration that the launch already holds."""
    native = agent.kwargs.get("config")
    if native is None:
        agent.kwargs["config_file"] = str(file)
        return
    # Harbor takes a file or a configuration, not both.
    frame = yaml.safe_load(file.read_text())
    agent.kwargs["config"] = {**frame, **native, "agent": {**frame["agent"], **native.get("agent", {})}}


@dataclass(frozen=True)
class TaskAgent:
    """The agent a task runs, and what a launch of it must satisfy."""

    name: str
    import_path: str
    names_route: Callable[[str], bool]
    refusal: str
    # Harbor's resolved provider for this agent's Bedrock connection: Claude
    # Code resolves Bedrock mode as no provider (claude_code.py:221-227, 2016).
    provider: str | None
    provider_route: str
    build: Callable[[str, str, float, int | None, str | None], AgentConfig]


MINI_SWE_AGENT = TaskAgent(
    name="mini-swe-agent",
    import_path="mcp_adapter.locked_agent:LockedMiniSweAgent",
    names_route=converse_route,
    refusal="Only Bedrock Runtime/Converse model identifiers are supported",
    provider="amazon-bedrock",
    provider_route="Bedrock Runtime Converse",
    build=agent_config,
)


CLAUDE_CODE = TaskAgent(
    name="claude-code",
    import_path="mcp_adapter.locked_agent:LockedClaudeCode",
    names_route=invoke_route,
    refusal=(
        "MCP tasks run Claude Code on Bedrock: use bedrock/ followed by an "
        "Anthropic model ID or inference profile, such as "
        "bedrock/global.anthropic.claude-opus-5-5"
    ),
    provider=None,
    provider_route="Bedrock Runtime InvokeModel",
    build=claude_code_agent_config,
)


AGENTS_BY_IMPORT_PATH = {agent.import_path: agent for agent in (MINI_SWE_AGENT, CLAUDE_CODE)}


def task_agent(config: HarborTaskConfig) -> TaskAgent:
    """A task that declares MCP servers runs the native MCP client.

    Harbor hands a task's servers to whichever agent runs it, and Mini's
    integration only lists them in its prompt (mini_swe_agent.py:855-863):
    Mini has no MCP client and acts through Bash. Such a task therefore runs
    Claude Code, which registers the servers and calls their tools itself.
    """
    return CLAUDE_CODE if config.environment.mcp_servers else MINI_SWE_AGENT
